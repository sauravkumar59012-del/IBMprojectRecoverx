"""
RECOVERX — Phase 4 tests for deterministic demo dataset, simulator safety,
recovery scenarios (normal, missing, modified, extra, unknown, large, nested,
interrupted), malformed manifest fixture, and repeated execution.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from app.config import get_settings
from app.core.hashing import CHUNK_SIZE, hash_file
from app.models.orm import Drill

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS_DIR = _PROJECT_ROOT / "scripts"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_script(name: str):
    path = _SCRIPTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_script_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"test_script_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestDemoSafetyGuards:
    def test_assert_is_demo_dir_accepts_canonical_path(self, tmp_path):
        mod = _load_script("reset_demo")
        valid = tmp_path / "data" / "demo"
        valid.mkdir(parents=True)
        assert mod.assert_is_demo_dir(valid) == valid.resolve()

    def test_assert_is_demo_dir_rejects_wrong_paths(self, tmp_path):
        mod = _load_script("reset_demo")
        bad_paths = [
            tmp_path,
            tmp_path / "demo",
            tmp_path / "data" / "other",
            tmp_path / "data" / "demo" / "subdir",
            tmp_path / "user_backups",
        ]
        for bad in bad_paths:
            bad.mkdir(parents=True, exist_ok=True)
            with pytest.raises(mod.DemoPathSafetyError, match="Aborting: target directory"):
                mod.assert_is_demo_dir(bad)

    def test_reset_demo_cli_aborts_on_invalid_target_via_helper(self, tmp_path, capsys):
        mod = _load_script("reset_demo")
        # Ensure CLI parser never accepts an arbitrary deletion path argument
        with pytest.raises(SystemExit) as exc_info:
            mod.main(["--no-api", str(tmp_path)])
        assert exc_info.value.code != 0

    def test_reset_demo_filesystem_creates_deterministic_tree(self, tmp_path):
        mod = _load_script("reset_demo")
        # Safe isolated project root with data/demo suffix
        demo_dir, manifest_path = mod.reset_demo_filesystem(tmp_path)
        assert demo_dir == (tmp_path / "data" / "demo").resolve()
        assert manifest_path == (tmp_path / "data" / "manifests" / "demo_manifest.json").resolve()
        assert (demo_dir / "EXPECTED_RESULTS.md").exists()
        assert (demo_dir / "My Documents" / "annual report 2024.txt").exists()
        assert (demo_dir / "archives" / "2026" / "q4" / "ledger_snapshot.csv").exists()
        assert not (demo_dir / "critical" / "deleted_recovery_key.txt").exists()

        # Verify determinism: second reset produces identical manifest JSON
        first_manifest = manifest_path.read_text(encoding="utf-8")
        mod.reset_demo_filesystem(tmp_path)
        second_manifest = manifest_path.read_text(encoding="utf-8")
        assert first_manifest == second_manifest


class TestDemoApiAndWorkflowScenarios:
    def test_demo_reset_and_run_deterministic_repeated_execution(
        self, client, tmp_path, monkeypatch
    ):
        # Allow data/demo in RECOVERX_ALLOWED_ROOTS alongside a simulated user source
        user_src = tmp_path / "user_important"
        user_src.mkdir()
        user_file = user_src / "keep_me.txt"
        user_file.write_text("user data must never be touched", encoding="utf-8")

        demo_root = _PROJECT_ROOT / "data"
        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", f"{demo_root},{tmp_path}")
        get_settings.cache_clear()
        try:
            r_user = client.post(
                "/api/v1/sources/local",
                json={"name": "User Backup", "root_path": str(user_src)},
            )
            assert r_user.status_code == 201

            # Execute demo twice in a row to verify repeatability and determinism
            results = []
            for _ in range(2):
                r_run = client.post("/api/v1/demo/run")
                assert r_run.status_code == 202, r_run.text
                run_body = r_run.json()

                cov = run_body["coverage"]
                assert cov["total_in_manifest"] == 8
                assert cov["present"] == 6
                assert cov["missing"] == 1
                assert cov["metadata_differ"] == 1
                assert cov["extra_in_backup"] == 1

                drill = client.get(f"/api/v1/drills/{run_body['drill_id']}").json()
                assert drill["status"] == "COMPLETE"
                assert drill["total_files"] == 8
                assert drill["pass_count"] == 5
                assert drill["fail_count"] == 1
                assert drill["unknown_count"] == 2
                assert drill["error_count"] == 0
                results.append(drill)

            # Verify identical per-file status mapping across runs
            map1 = {i["relative_path"]: i["status"] for i in results[0]["drill_items"]}
            map2 = {i["relative_path"]: i["status"] for i in results[1]["drill_items"]}
            assert map1 == map2
            assert map1["EXPECTED_RESULTS.md"] == "PASS"
            assert map1["config/app_settings.json"] == "PASS"
            assert map1["My Documents/annual report 2024.txt"] == "PASS"
            assert map1["archives/2026/q4/ledger_snapshot.csv"] == "PASS"
            assert map1["logs/system_events.log"] == "PASS"
            assert map1["records/customer_export.csv"] == "FAIL"
            assert map1["notes/untracked_notes.txt"] == "UNKNOWN"
            assert map1["temp/extra_unlisted_artifact.txt"] == "UNKNOWN"

            # User backup source and file must remain completely untouched
            assert user_file.exists()
            assert user_file.read_text(encoding="utf-8") == "user data must never be touched"
            sources = client.get("/api/v1/sources").json()
            assert any(s["name"] == "User Backup" for s in sources)
        finally:
            get_settings.cache_clear()

    def test_large_multi_chunk_file_drill_pass(self, client, tmp_path):
        """Generate a temporary >2 MiB file and verify chunked hash via drill."""
        src = tmp_path / "large_file_src"
        src.mkdir()
        big_file = src / "nested" / "multi_chunk.bin"
        big_file.parent.mkdir()
        # 2.5 MiB deterministic payload (>40 chunks of 64 KiB)
        payload = (b"RECOVERX_CHUNK_VERIFY_" * 120_000)[: 2 * 1024 * 1024 + 12345]
        assert len(payload) > CHUNK_SIZE * 32
        big_file.write_bytes(payload)

        r_src = client.post("/api/v1/sources/local", json={"name": "Large", "root_path": str(src)})
        sid = r_src.json()["id"]
        scan_id = client.post(f"/api/v1/sources/{sid}/scan").json()["scan_id"]
        items = client.get(f"/api/v1/sources/{sid}/items").json()["items"]
        man_id = client.post(
            "/api/v1/manifests",
            json={"source_id": sid, "scan_id": scan_id, "name": "LargeMan"},
        ).json()["id"]

        drill_id = client.post(
            "/api/v1/drills",
            json={
                "source_id": sid,
                "scan_id": scan_id,
                "item_ids": [items[0]["id"]],
                "manifest_id": man_id,
            },
        ).json()["drill_id"]

        detail = client.get(f"/api/v1/drills/{drill_id}").json()
        assert detail["status"] == "COMPLETE"
        assert detail["pass_count"] == 1
        assert detail["bytes_restored"] == len(payload)
        assert detail["drill_items"][0]["restored_hash"] == hash_file(big_file)

    def test_malformed_manifest_fixture_rejected(self, client, tmp_path):
        fixture = _FIXTURES_DIR / "malformed_manifest.json"
        assert fixture.exists()

        src = tmp_path / "fixture_src"
        src.mkdir()
        (src / "bad.json").write_bytes(fixture.read_bytes())

        sid = client.post(
            "/api/v1/sources/local", json={"name": "FixSrc", "root_path": str(src)}
        ).json()["id"]
        r = client.post(
            "/api/v1/manifests/import",
            json={"source_id": sid, "name": "Bad", "file_path": str(src / "bad.json")},
        )
        assert r.status_code == 422

    def test_unexpected_exception_during_drill_marks_error(
        self, client, db, demo_source_dir, monkeypatch
    ):
        sid = client.post(
            "/api/v1/sources/local",
            json={"name": "CrashSrc", "root_path": str(demo_source_dir)},
        ).json()["id"]
        scan_id = client.post(f"/api/v1/sources/{sid}/scan").json()["scan_id"]
        items = client.get(f"/api/v1/sources/{sid}/items").json()["items"]

        from app.services import drill_service

        def _boom(*args, **kwargs):
            raise RuntimeError("simulated-unexpected-io-crash")

        monkeypatch.setattr(drill_service, "Report", _boom)
        drill_id = client.post(
            "/api/v1/drills",
            json={"source_id": sid, "scan_id": scan_id, "item_ids": [items[0]["id"]]},
        ).json()["drill_id"]

        row = db.query(Drill).filter(Drill.id == drill_id).one()
        assert row.status == "ERROR"
        assert "RuntimeError" in (row.error_detail or "")
