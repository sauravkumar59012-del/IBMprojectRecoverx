"""
RECOVERX — Phase 3 tests for critical bug fixes, workflow completion, and edge cases.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.connectors.base import BackupItemData
from app.connectors.local import LocalFolderConnector
from app.db.session import Base
from app.main import _mark_interrupted_drills_as_error, create_app
from app.models.orm import Drill, Scan, Source


def _register_and_scan(
    client: TestClient, path: Path, name: str = "P3 Source"
) -> tuple[str, str, list[dict]]:
    r = client.post("/api/v1/sources/local", json={"name": name, "root_path": str(path)})
    assert r.status_code == 201, r.text
    source_id = r.json()["id"]
    r_scan = client.post(f"/api/v1/sources/{source_id}/scan")
    assert r_scan.status_code == 202
    scan_id = r_scan.json()["scan_id"]
    r_items = client.get(f"/api/v1/sources/{source_id}/items?per_page=200")
    assert r_items.status_code == 200
    return source_id, scan_id, r_items.json()["items"]


class TestDrillValidationAndLargeBatch:
    def test_drill_missing_scan_id_returns_422(self, client, demo_source_dir):
        source_id, _, items = _register_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={
                "source_id": source_id,
                "scan_id": "",
                "item_ids": [items[0]["id"]],
            },
        )
        assert r.status_code == 422

    def test_large_batch_over_200_files_scan_paginate_and_drill(self, client, tmp_path):
        src = tmp_path / "large_batch"
        src.mkdir()
        for i in range(215):
            (src / f"item_{i:03d}.txt").write_text(f"payload-{i}", encoding="utf-8")

        r = client.post("/api/v1/sources/local", json={"name": "Batch215", "root_path": str(src)})
        assert r.status_code == 201
        source_id = r.json()["id"]
        r_scan = client.post(f"/api/v1/sources/{source_id}/scan")
        scan_id = r_scan.json()["scan_id"]

        page1 = client.get(f"/api/v1/sources/{source_id}/items?page=1&per_page=200").json()
        page2 = client.get(f"/api/v1/sources/{source_id}/items?page=2&per_page=200").json()
        assert page1["total"] == 215
        assert page1["pages"] == 2
        assert page1["scan_id"] == scan_id
        assert len(page1["items"]) == 200
        assert len(page2["items"]) == 15

        all_ids = [i["id"] for i in page1["items"]] + [i["id"] for i in page2["items"]]
        r_man = client.post(
            "/api/v1/manifests",
            json={"source_id": source_id, "scan_id": scan_id, "name": "Batch Manifest"},
        )
        assert r_man.status_code == 201
        manifest_id = r_man.json()["id"]

        r_drill = client.post(
            "/api/v1/drills",
            json={
                "source_id": source_id,
                "scan_id": scan_id,
                "item_ids": all_ids,
                "manifest_id": manifest_id,
            },
        )
        assert r_drill.status_code == 202
        drill_id = r_drill.json()["drill_id"]

        detail = client.get(f"/api/v1/drills/{drill_id}").json()
        assert detail["status"] == "COMPLETE"
        assert detail["total_files"] == 215
        assert detail["pass_count"] == 215
        assert detail["elapsed_seconds"] is not None
        assert detail["elapsed_seconds"] >= 0

    def test_cleanup_refused_while_drill_running(self, db, client, demo_source_dir):
        source_id, scan_id, items = _register_and_scan(client, demo_source_dir)
        from app.config import get_settings

        settings = get_settings()
        settings.ensure_dirs()
        drill_id = str(uuid.uuid4())
        test_dir = settings.test_runs_dir / drill_id
        test_dir.mkdir(parents=True, exist_ok=False)
        drill = Drill(
            id=drill_id,
            source_id=source_id,
            scan_id=scan_id,
            status="RUNNING",
            test_dir=str(test_dir),
            started_at=datetime.now(UTC).isoformat(),
            total_files=1,
        )
        db.add(drill)
        db.commit()

        r = client.request(
            "DELETE",
            f"/api/v1/drills/{drill_id}",
            content=json.dumps({"confirm": True}),
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 409

    def test_delete_with_non_json_content_type_returns_415(self, client):
        r = client.request(
            "DELETE",
            "/api/v1/drills/some-id",
            content=b"confirm=true",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r.status_code == 415


class TestTOCTOUAndSanitization:
    def test_toctou_change_marks_error_and_removes_partial_copy(self, client, tmp_path):
        src = tmp_path / "toctou_src"
        src.mkdir()
        target = src / "mutating.txt"
        target.write_text("initial", encoding="utf-8")

        source_id, scan_id, items = _register_and_scan(client, src)

        orig_copy = LocalFolderConnector.copy_to_test_area

        def _copy_and_mutate(self, item: BackupItemData, dest_dir: Path) -> Path:
            dest = orig_copy(self, item, dest_dir)
            target.write_text("mutated-during-copy-longer", encoding="utf-8")
            return dest

        with patch.object(LocalFolderConnector, "copy_to_test_area", _copy_and_mutate):
            r = client.post(
                "/api/v1/drills",
                json={
                    "source_id": source_id,
                    "scan_id": scan_id,
                    "item_ids": [items[0]["id"]],
                },
            )
            assert r.status_code == 202
            drill_id = r.json()["drill_id"]

        detail = client.get(f"/api/v1/drills/{drill_id}").json()
        assert detail["status"] == "ERROR"
        assert detail["error_count"] == 1
        item_out = detail["drill_items"][0]
        assert item_out["status"] == "ERROR"
        assert "changed-during-test" in (item_out["error_detail"] or "")
        assert item_out["restored_path"] is None
        from app.config import get_settings

        assert not any((get_settings().test_runs_dir / drill_id).rglob("*"))

    def test_copy_to_test_area_sanitizes_reserved_component(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        dest = tmp_path / "dest"
        dest.mkdir()
        # Write a real file named normal.txt, then simulate item with reserved name?
        # On Windows we can't create a file literally named CON, so verify destination
        # component sanitization when source has a leading dot or space or nested path.
        (src / "sub").mkdir()
        f = src / "sub" / ".leading_dot.txt"
        f.write_bytes(b"safe")

        conn = LocalFolderConnector("src-1", src)
        item = BackupItemData(
            source_id="src-1",
            provider="local",
            item_id="sub/.leading_dot.txt",
            relative_path="sub/.leading_dot.txt",
            size_bytes=4,
            modified_at=datetime.now(UTC),
        )
        restored = conn.copy_to_test_area(item, dest)
        assert restored.exists()
        assert restored.name == "leading_dot.txt"


class TestInventorySortingFiltersAndFreshness:
    def test_inventory_sort_and_size_filter(self, client, tmp_path):
        src = tmp_path / "inv_src"
        src.mkdir()
        (src / "small.txt").write_bytes(b"a")
        (src / "medium.txt").write_bytes(b"b" * 100)
        (src / "large.txt").write_bytes(b"c" * 500)

        source_id, _, _ = _register_and_scan(client, src)

        r_desc = client.get(
            f"/api/v1/sources/{source_id}/items?sort_by=size_bytes&sort_dir=desc"
        )
        assert r_desc.status_code == 200
        names = [i["relative_path"] for i in r_desc.json()["items"]]
        assert names == ["large.txt", "medium.txt", "small.txt"]

        r_filtered = client.get(
            f"/api/v1/sources/{source_id}/items?min_size=50&max_size=200"
        )
        assert r_filtered.status_code == 200
        assert [i["relative_path"] for i in r_filtered.json()["items"]] == ["medium.txt"]

    def test_freshness_endpoint_reports_stale_and_disclaimer(self, client, tmp_path):
        src = tmp_path / "fresh_src"
        src.mkdir()
        old_file = src / "old.txt"
        old_file.write_text("old", encoding="utf-8")
        old_ts = time.time() - (45 * 86_400)
        os.utime(old_file, (old_ts, old_ts))
        (src / "new.txt").write_text("new", encoding="utf-8")

        source_id, scan_id, _ = _register_and_scan(client, src)

        r = client.get(f"/api/v1/sources/{source_id}/freshness?stale_days=30")
        assert r.status_code == 200
        body = r.json()
        assert body["source_id"] == source_id
        assert body["scan_id"] == scan_id
        assert body["total_items"] == 2
        assert body["stale_item_count"] == 1
        assert body["scan_age_seconds"] is not None
        assert "do not prove" in body["disclaimer"].lower()


class TestManifestImportAndCoverageTimestamp:
    def test_import_manifest_via_entries_and_delete_cleanup(self, client, demo_source_dir):
        source_id, _, items = _register_and_scan(client, demo_source_dir)
        entries = [
            {
                "relative_path": item["relative_path"],
                "size_bytes": item["size_bytes"],
                "modified_at": item["modified_at"],
                "sha256": None,
            }
            for item in items
        ]
        r = client.post(
            "/api/v1/manifests/import",
            json={"source_id": source_id, "name": "Imported", "entries": entries},
        )
        assert r.status_code == 201
        man = r.json()
        assert man["file_path"] == f"manifests/{man['id']}.json"
        from app.config import get_settings

        man_path = get_settings().manifests_dir / f"{man['id']}.json"
        assert man_path.exists()

        # Delete removes DB row and managed JSON file
        r_del = client.delete(f"/api/v1/manifests/{man['id']}")
        assert r_del.status_code == 204
        assert not man_path.exists()

    def test_import_manifest_rejects_outside_file_path_and_traversal_entry(
        self, client, demo_source_dir, tmp_path
    ):
        source_id, _, _ = _register_and_scan(client, demo_source_dir)
        outside = tmp_path / "outside.json"
        outside.write_text('{"entries": []}', encoding="utf-8")

        r1 = client.post(
            "/api/v1/manifests/import",
            json={"source_id": source_id, "name": "BadPath", "file_path": str(outside)},
        )
        assert r1.status_code == 422

        r2 = client.post(
            "/api/v1/manifests/import",
            json={
                "source_id": source_id,
                "name": "Traversal",
                "entries": [
                    {
                        "relative_path": "../secret.txt",
                        "size_bytes": 10,
                        "modified_at": datetime.now(UTC).isoformat(),
                    }
                ],
            },
        )
        assert r2.status_code == 422

    def test_coverage_detects_modified_at_difference(self, client, demo_source_dir):
        source_id, _, items = _register_and_scan(client, demo_source_dir)
        entries = [
            {
                "relative_path": item["relative_path"],
                "size_bytes": item["size_bytes"],
                "modified_at": (
                    datetime.now(UTC) - timedelta(days=5)
                ).isoformat()
                if idx == 0
                else item["modified_at"],
            }
            for idx, item in enumerate(items)
        ]
        r_man = client.post(
            "/api/v1/manifests/import",
            json={"source_id": source_id, "name": "DiffTime", "entries": entries},
        )
        assert r_man.status_code == 201
        r_cov = client.post(
            "/api/v1/coverage/check",
            json={"source_id": source_id, "manifest_id": r_man.json()["id"]},
        )
        assert r_cov.status_code == 200
        body = r_cov.json()
        assert body["metadata_differ"] == 1
        assert body["present"] == len(items) - 1


class TestOverviewAndInterruptedStartup:
    def test_overview_empty_database_and_single_scanned_source_zero_drills(
        self, client, demo_source_dir
    ):
        r_empty = client.get("/api/v1/overview")
        assert r_empty.status_code == 200
        empty = r_empty.json()
        assert empty["total_sources"] == 0
        assert empty["total_inventoried_files"] == 0
        assert empty["total_drills"] == 0
        assert empty["total_bytes_verified"] == 0
        assert empty["latest_drill_id"] is None

        # Register + scan source with 0 drills
        _register_and_scan(client, demo_source_dir)
        r_scanned = client.get("/api/v1/overview")
        assert r_scanned.status_code == 200
        scanned = r_scanned.json()
        assert scanned["total_sources"] == 1
        assert scanned["total_inventoried_files"] == 3
        assert scanned["total_drills"] == 0
        assert scanned["files_needing_attention"] == 0

    def test_openapi_exposes_overview_and_manifests_import_routes(self, client):
        r = client.get("/api/openapi.json")
        assert r.status_code == 200
        paths = r.json()["paths"]
        assert "/api/v1/overview" in paths
        assert "/api/v1/manifests/import" in paths
        assert "post" in paths["/api/v1/manifests/import"]
        assert "/api/v1/demo/reset" in paths
        assert "/api/v1/demo/run" in paths

    def test_overview_aggregates_all_drills_beyond_five(self, client, demo_source_dir):
        source_id, scan_id, items = _register_and_scan(client, demo_source_dir)
        item_ids = [i["id"] for i in items]
        for _ in range(6):
            r = client.post(
                "/api/v1/drills",
                json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
            )
            assert r.status_code == 202

        ov = client.get("/api/v1/overview").json()
        assert ov["total_sources"] == 1
        assert ov["enabled_sources"] == 1
        assert ov["total_inventoried_files"] == len(items)
        assert ov["total_drills"] == 6
        assert ov["total_reports"] == 6
        assert ov["total_unknown"] == 6 * len(items)
        assert ov["files_needing_attention"] == len(items)

    def test_interrupted_scan_and_drill_marked_error_and_file_db_background(
        self, tmp_path, monkeypatch
    ):
        db_file = tmp_path / "real_test.db"
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        db_url = f"sqlite:///{db_file}"

        monkeypatch.setenv("RECOVERX_DATA_DIR", str(data_dir))
        monkeypatch.setenv("RECOVERX_DATABASE_URL", db_url)

        import app.db.session as db_session_module
        from app.config import get_settings

        get_settings.cache_clear()
        db_session_module._engine = None
        db_session_module._SessionLocal = None

        eng = create_engine(db_url, connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _pragmas(conn, _rec):
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        Base.metadata.create_all(bind=eng)
        session_local = sessionmaker(bind=eng, autocommit=False, autoflush=False)

        # Seed stuck RUNNING scan and PENDING drill
        s = session_local()
        src_dir = tmp_path / "backup_src"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("alpha", encoding="utf-8")
        src_id = str(uuid.uuid4())
        scan_id = str(uuid.uuid4())
        drill_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        s.add(
            Source(
                id=src_id,
                name="RealDB",
                provider="local",
                root_path=str(src_dir),
                created_at=now,
                updated_at=now,
            )
        )
        s.flush()
        s.add(Scan(id=scan_id, source_id=src_id, status="RUNNING", started_at=now))
        s.flush()
        s.add(
            Drill(
                id=drill_id,
                source_id=src_id,
                scan_id=scan_id,
                status="PENDING",
                test_dir=str(data_dir / "test_runs" / drill_id),
                started_at=now,
            )
        )
        s.commit()
        s.close()

        # Run startup recovery
        _mark_interrupted_drills_as_error()

        s2 = session_local()
        assert s2.query(Scan).filter(Scan.id == scan_id).one().status == "ERROR"
        assert s2.query(Drill).filter(Drill.id == drill_id).one().status == "ERROR"
        s2.close()

        # Now run a live scan & drill through TestClient WITHOUT overriding get_db
        app_instance = create_app()
        with TestClient(app_instance) as c:
            r_scan = c.post(f"/api/v1/sources/{src_id}/scan")
            assert r_scan.status_code == 202
            new_scan_id = r_scan.json()["scan_id"]
            scan_out = c.get(f"/api/v1/sources/{src_id}/scans/{new_scan_id}").json()
            assert scan_out["status"] == "COMPLETE"
            assert scan_out["item_count"] == 1

            items = c.get(f"/api/v1/sources/{src_id}/items").json()["items"]
            r_drill = c.post(
                "/api/v1/drills",
                json={"source_id": src_id, "scan_id": new_scan_id, "item_ids": [items[0]["id"]]},
            )
            assert r_drill.status_code == 202
            new_drill_id = r_drill.json()["drill_id"]
            drill_out = c.get(f"/api/v1/drills/{new_drill_id}").json()
            assert drill_out["status"] == "COMPLETE"
            assert drill_out["unknown_count"] == 1

        eng.dispose()
        get_settings.cache_clear()
        db_session_module._engine = None
        db_session_module._SessionLocal = None
