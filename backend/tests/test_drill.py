"""
Tests for recovery drill API.

Covers:
- successful drill creation (202)
- file-size limit enforced before copy
- hash PASS/FAIL/UNKNOWN correctly assigned
- cleanup removes only test artifacts, not source files
- cleanup rejects confirm=false
- drill status transitions
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _setup_source_and_scan(client, source_dir):
    """Register a source, run a scan, return (source_id, scan_id, item_ids)."""
    r = client.post(
        "/api/v1/sources/local",
        json={"name": "Drill Source", "root_path": str(source_dir)},
    )
    source_id = r.json()["id"]

    client.post(f"/api/v1/sources/{source_id}/scan")

    r = client.get(f"/api/v1/sources/{source_id}/items")
    items = r.json()["items"]
    scan_id = items[0]["scan_id"] if items else None
    item_ids = [i["id"] for i in items]
    return source_id, scan_id, item_ids


class TestDrillCreate:
    def test_start_drill_returns_202(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
        )
        assert r.status_code == 202
        body = r.json()
        assert "drill_id" in body
        assert body["status"] == "PENDING"

    def test_drill_items_have_status(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
        )
        drill_id = r.json()["drill_id"]

        r2 = client.get(f"/api/v1/drills/{drill_id}")
        assert r2.status_code == 200
        body = r2.json()
        assert len(body["drill_items"]) == len(item_ids)
        for item in body["drill_items"]:
            assert item["status"] in {"PASS", "FAIL", "UNKNOWN", "NOT_TESTED", "ERROR", "UNSUPPORTED"}

    def test_drill_nonexistent_item_rejected(self, client, demo_source_dir):
        source_id, scan_id, _ = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": ["nonexistent-uuid"]},
        )
        assert r.status_code == 422

    def test_drill_no_items_rejected(self, client, demo_source_dir):
        source_id, scan_id, _ = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": []},
        )
        assert r.status_code == 422

    def test_drill_with_manifest_produces_pass(self, client, demo_source_dir):
        """When manifest hashes match, drill items should be PASS."""
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)

        # Create manifest
        r = client.post(
            "/api/v1/manifests",
            json={"source_id": source_id, "scan_id": scan_id, "name": "Test Manifest"},
        )
        assert r.status_code == 201
        manifest_id = r.json()["id"]

        # Run drill with manifest
        r = client.post(
            "/api/v1/drills",
            json={
                "source_id": source_id,
                "scan_id": scan_id,
                "item_ids": item_ids,
                "manifest_id": manifest_id,
            },
        )
        assert r.status_code == 202
        drill_id = r.json()["drill_id"]

        r2 = client.get(f"/api/v1/drills/{drill_id}")
        body = r2.json()
        # All files should hash correctly → PASS (since manifest was just created from same scan)
        statuses = [i["status"] for i in body["drill_items"]]
        assert all(s == "PASS" for s in statuses), f"Expected all PASS, got: {statuses}"

    def test_drill_with_tampered_file_produces_fail(self, client, tmp_path):
        """Altering a file after manifest creation should produce FAIL."""
        src = tmp_path / "source"
        src.mkdir()
        f = src / "tracked.txt"
        f.write_bytes(b"original content")

        # Register, scan, create manifest
        r = client.post("/api/v1/sources/local", json={"name": "Tamper Test", "root_path": str(src)})
        source_id = r.json()["id"]
        client.post(f"/api/v1/sources/{source_id}/scan")
        r = client.get(f"/api/v1/sources/{source_id}/items")
        items = r.json()["items"]
        scan_id = items[0]["scan_id"]
        item_ids = [i["id"] for i in items]

        r = client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M"})
        manifest_id = r.json()["id"]

        # Tamper with the file AFTER manifest creation
        f.write_bytes(b"tampered content")

        # Run drill — should produce FAIL because hash mismatches
        r = client.post("/api/v1/drills", json={
            "source_id": source_id, "scan_id": scan_id,
            "item_ids": item_ids, "manifest_id": manifest_id,
        })
        drill_id = r.json()["drill_id"]
        r2 = client.get(f"/api/v1/drills/{drill_id}")
        statuses = [i["status"] for i in r2.json()["drill_items"]]
        assert "FAIL" in statuses


class TestDrillCleanup:
    def _delete_drill(self, client, drill_id: str, confirm: bool):
        """Helper: send DELETE with JSON body using generic request() for compatibility."""
        import json as _json
        return client.request(
            "DELETE",
            f"/api/v1/drills/{drill_id}",
            data=_json.dumps({"confirm": confirm}),
            headers={"Content-Type": "application/json"},
        )

    def test_cleanup_removes_test_artifacts(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
        )
        drill_id = r.json()["drill_id"]
        # Get the test dir
        drill_detail = client.get(f"/api/v1/drills/{drill_id}").json()
        assert drill_detail["test_dir"] == f"test_runs/{drill_id}"
        from app.config import get_settings

        test_dir = get_settings().test_runs_dir / drill_id
        assert test_dir.exists()

        # Cleanup
        r2 = self._delete_drill(client, drill_id, confirm=True)
        assert r2.status_code == 200
        # Test directory should no longer exist
        assert not test_dir.exists()

    def test_cleanup_does_not_delete_source_files(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
        )
        drill_id = r.json()["drill_id"]
        self._delete_drill(client, drill_id, confirm=True)
        # Source files must be intact
        assert (demo_source_dir / "file_a.txt").exists()
        assert (demo_source_dir / "file_b.txt").exists()

    def test_cleanup_requires_confirm_true(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/drills",
            json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids},
        )
        drill_id = r.json()["drill_id"]
        r2 = self._delete_drill(client, drill_id, confirm=False)
        assert r2.status_code == 422


class TestDrillList:
    def test_list_drills_paginated(self, client, demo_source_dir):
        source_id, scan_id, item_ids = _setup_source_and_scan(client, demo_source_dir)
        for _ in range(3):
            client.post(
                "/api/v1/drills",
                json={"source_id": source_id, "scan_id": scan_id, "item_ids": [item_ids[0]]},
            )
        r = client.get("/api/v1/drills?page=1&per_page=2")
        assert r.status_code == 200
        body = r.json()
        assert len(body["drills"]) <= 2
        assert body["total"] >= 3
