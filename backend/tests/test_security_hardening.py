"""
RECOVERX — Security hardening tests (RECOVERX_ALLOWED_ROOTS & API path privacy).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.models.orm import Drill, Manifest, Report, Source


class TestAllowedRootsProtection:
    def test_settings_rejects_wildcard_allowed_roots(self):
        with pytest.raises((ValidationError, ValueError)):
            Settings(recoverx_allowed_roots="*")

    def test_settings_rejects_filesystem_anchor_in_allowed_roots(self, tmp_path):
        anchor = Path(tmp_path.resolve().anchor)
        with pytest.raises((ValidationError, ValueError)):
            Settings(recoverx_allowed_roots=str(anchor))

    def test_explicit_allowed_roots_accepts_inside_and_rejects_outside(
        self, client, tmp_path, monkeypatch
    ):
        approved = tmp_path / "approved_backups"
        nested = approved / "daily"
        outside = tmp_path / "unapproved_dir"
        nested.mkdir(parents=True)
        outside.mkdir(parents=True)
        (nested / "ok.txt").write_text("ok", encoding="utf-8")
        (outside / "secret.txt").write_text("secret", encoding="utf-8")

        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", str(approved))
        get_settings.cache_clear()
        try:
            r_ok = client.post(
                "/api/v1/sources/local",
                json={"name": "Approved Nested", "root_path": str(nested)},
            )
            assert r_ok.status_code == 201
            assert r_ok.json()["root_path"] == "approved_backups/daily"

            r_bad = client.post(
                "/api/v1/sources/local",
                json={"name": "Outside", "root_path": str(outside)},
            )
            assert r_bad.status_code == 403
            assert str(outside) not in r_bad.text
            assert str(tmp_path) not in r_bad.text

            # Traversal out of approved root must also be rejected
            traversal = f"{approved}/../unapproved_dir"
            r_trav = client.post(
                "/api/v1/sources/local",
                json={"name": "Traversal", "root_path": traversal},
            )
            assert r_trav.status_code == 403
            assert str(tmp_path) not in r_trav.text
        finally:
            get_settings.cache_clear()

    def test_internal_recoverx_data_dir_rejected_as_source(self, client, tmp_path, monkeypatch):
        data_dir = get_settings().recoverx_data_dir.resolve()
        sub = data_dir / "manifests"
        sub.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", str(tmp_path))
        get_settings.cache_clear()
        try:
            r = client.post(
                "/api/v1/sources/local",
                json={"name": "Internal Data", "root_path": str(sub)},
            )
            assert r.status_code == 403
        finally:
            get_settings.cache_clear()

    def test_production_env_without_allowed_roots_rejects_temp_dir(
        self, client, tmp_path, monkeypatch
    ):
        src = tmp_path / "temp_backup"
        src.mkdir()
        monkeypatch.setenv("RECOVERX_ENV", "production")
        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", "")
        get_settings.cache_clear()
        try:
            r = client.post(
                "/api/v1/sources/local",
                json={"name": "Temp In Prod", "root_path": str(src)},
            )
            assert r.status_code == 403
        finally:
            get_settings.cache_clear()

    @pytest.mark.skipif(
        os.name == "nt",
        reason="Symlink creation requires elevated privileges on Windows",
    )
    def test_symlink_escape_from_allowed_root_rejected(self, client, tmp_path, monkeypatch):
        approved = tmp_path / "approved"
        outside = tmp_path / "outside"
        approved.mkdir()
        outside.mkdir()
        escape_link = approved / "link_out"
        escape_link.symlink_to(outside)

        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", str(approved))
        get_settings.cache_clear()
        try:
            r = client.post(
                "/api/v1/sources/local",
                json={"name": "Symlink Escape", "root_path": str(escape_link)},
            )
            assert r.status_code == 403
        finally:
            get_settings.cache_clear()


class TestApiPathPrivacy:
    def test_all_api_responses_redact_host_paths_while_preserving_db_paths(
        self, client, db, tmp_path, monkeypatch
    ):
        approved = tmp_path / "vault"
        src = approved / "team_docs"
        src.mkdir(parents=True)
        (src / "report.txt").write_text("evidence", encoding="utf-8")

        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", str(approved))
        get_settings.cache_clear()
        try:
            host_marker = str(tmp_path.resolve())

            # 1. Source registration
            r_src = client.post(
                "/api/v1/sources/local",
                json={"name": "Vault Docs", "root_path": str(src)},
            )
            assert r_src.status_code == 201
            src_body = r_src.json()
            source_id = src_body["id"]
            assert src_body["root_path"] == "vault/team_docs"
            assert host_marker not in json.dumps(src_body)

            # Internal DB still keeps canonical path
            db_src = db.query(Source).filter(Source.id == source_id).one()
            assert Path(db_src.root_path) == src.resolve()

            # 2. Scan & manifest
            r_scan = client.post(f"/api/v1/sources/{source_id}/scan")
            assert r_scan.status_code == 202
            scan_id = r_scan.json()["scan_id"]
            items = client.get(f"/api/v1/sources/{source_id}/items").json()["items"]

            r_man = client.post(
                "/api/v1/manifests",
                json={"source_id": source_id, "scan_id": scan_id, "name": "M1"},
            )
            assert r_man.status_code == 201
            man_body = r_man.json()
            assert man_body["file_path"] == f"manifests/{man_body['id']}.json"
            assert host_marker not in json.dumps(man_body)
            db_man = db.query(Manifest).filter(Manifest.id == man_body["id"]).one()
            assert Path(db_man.file_path).is_absolute()

            # 3. Drill start & detail
            r_drill = client.post(
                "/api/v1/drills",
                json={
                    "source_id": source_id,
                    "scan_id": scan_id,
                    "item_ids": [items[0]["id"]],
                    "manifest_id": man_body["id"],
                },
            )
            assert r_drill.status_code == 202
            drill_start = r_drill.json()
            drill_id = drill_start["drill_id"]
            assert drill_start["test_dir"] == f"test_runs/{drill_id}"
            assert host_marker not in json.dumps(drill_start)

            r_detail = client.get(f"/api/v1/drills/{drill_id}")
            assert r_detail.status_code == 200
            detail = r_detail.json()
            assert detail["test_dir"] == f"test_runs/{drill_id}"
            assert detail["drill_items"][0]["restored_path"] == f"test_runs/{drill_id}/report.txt"
            assert host_marker not in json.dumps(detail)

            db_drill = db.query(Drill).filter(Drill.id == drill_id).one()
            assert Path(db_drill.test_dir).is_absolute()

            # 4. Reports export & ReportOut redaction
            reps = client.get("/api/v1/reports").json()["reports"]
            rep_id = reps[0]["id"]
            client.get(f"/api/v1/reports/{rep_id}/export?format=json")
            client.get(f"/api/v1/reports/{rep_id}/export?format=csv")
            rep_detail = client.get(f"/api/v1/reports/{rep_id}").json()
            assert rep_detail["json_path"] == f"reports/report-{rep_id}.json"
            assert rep_detail["csv_path"] == f"reports/report-{rep_id}.csv"
            assert host_marker not in json.dumps(rep_detail)
            db_rep = db.query(Report).filter(Report.id == rep_id).one()
            assert db_rep.json_path and Path(db_rep.json_path).is_absolute()

            # 5. Cleanup response redacts deleted_paths
            r_clean = client.request(
                "DELETE",
                f"/api/v1/drills/{drill_id}",
                content=json.dumps({"confirm": True}),
                headers={"Content-Type": "application/json"},
            )
            assert r_clean.status_code == 200
            clean_body = r_clean.json()
            assert clean_body["deleted_paths"] == [f"test_runs/{drill_id}/report.txt"]
            assert host_marker not in json.dumps(clean_body)

            # 6. Error responses do not leak host paths
            r_missing = client.post(
                "/api/v1/sources/local",
                json={"name": "Missing", "root_path": str(approved / "nope")},
            )
            assert r_missing.status_code == 400
            assert host_marker not in r_missing.text
        finally:
            get_settings.cache_clear()
