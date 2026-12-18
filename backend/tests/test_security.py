"""
Tests for security controls in the application layer.

Covers:
- CORS wildcard rejection in Settings
- Content-Type enforcement (CSRF mitigation): POST with wrong Content-Type → 415
- Drill cleanup boundary: crafted test_dir outside test_runs/ → 422
- Drill with tampered manifest: error_detail surfaced on drill record
- File-size limit enforced before copy (via MAX_FILE_SIZE_BYTES)
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings


class TestCORSWildcardRejected:
    def test_wildcard_origin_rejected_at_settings_level(self):
        """Settings must reject RECOVERX_CORS_ORIGINS='*' at construction time."""
        with pytest.raises((ValidationError, ValueError)):
            Settings(recoverx_cors_origins="*")

    def test_mixed_wildcard_rejected(self):
        """A comma-separated list containing '*' must also be rejected."""
        with pytest.raises((ValidationError, ValueError)):
            Settings(recoverx_cors_origins="http://localhost:5173,*")

    def test_valid_origins_accepted(self):
        """Explicit origins must be accepted."""
        s = Settings(recoverx_cors_origins="http://localhost:5173,http://127.0.0.1:5173")
        assert "http://localhost:5173" in s.cors_origins_list


class TestContentTypeEnforcement:
    def test_post_with_json_body_and_correct_content_type_passes(self, client, demo_source_dir):
        """Baseline: a correctly-formed POST is accepted."""
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "CT Test", "root_path": str(demo_source_dir)},
        )
        assert r.status_code == 201

    def test_post_with_body_and_wrong_content_type_rejected(self, client, demo_source_dir):
        """POST with a body and Content-Type: text/plain must be rejected with 415."""
        r = client.post(
            "/api/v1/sources/local",
            content=json.dumps({"name": "Bad", "root_path": str(demo_source_dir)}).encode(),
            headers={"Content-Type": "text/plain"},
        )
        assert r.status_code == 415
        body = r.json()
        assert body["error"] == "UNSUPPORTED_MEDIA_TYPE"

    def test_post_with_body_and_form_content_type_rejected(self, client, demo_source_dir):
        """POST with application/x-www-form-urlencoded must be rejected with 415."""
        r = client.post(
            "/api/v1/sources/local",
            content=b"name=test&root_path=/tmp",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r.status_code == 415

    def test_post_with_no_body_passes(self, client, demo_source_dir):
        """POST with no body (like trigger scan) must NOT be rejected by the middleware."""
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "NB Source", "root_path": str(demo_source_dir)},
        )
        source_id = r.json()["id"]
        # Trigger scan — no body
        r2 = client.post(f"/api/v1/sources/{source_id}/scan")
        assert r2.status_code == 202


class TestCleanupBoundary:
    def test_cleanup_nonexistent_drill_returns_404(self, client):
        """Cleanup a drill_id that does not exist → 404."""
        import json as _json
        r = client.request(
            "DELETE",
            "/api/v1/drills/no-such-drill-id",
            data=_json.dumps({"confirm": True}),
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 404

    def test_cleanup_requires_confirm_body(self, client, demo_source_dir):
        """DELETE without a body should not crash — Pydantic rejects missing confirm field."""
        r = client.request(
            "DELETE",
            "/api/v1/drills/any-id",
            data=b"{}",
            headers={"Content-Type": "application/json"},
        )
        # confirm field is required and defaults to needing explicit true; {} → 422
        assert r.status_code in {422, 404}

    def test_cleanup_boundary_via_db_manipulation(self, db, tmp_path, client, demo_source_dir):
        """
        Simulate a crafted drill record whose test_dir points outside test_runs/.
        The cleanup endpoint must refuse with 422.
        """
        import uuid as _uuid
        from datetime import UTC, datetime
        from app.models.orm import Drill, Source

        # Register a real source so FK constraint is satisfied
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Boundary Test", "root_path": str(demo_source_dir)},
        )
        source_id = r.json()["id"]

        # Directly insert a drill record with a test_dir pointing outside test_runs/
        crafted_drill_id = str(_uuid.uuid4())
        crafted_test_dir = str(tmp_path / "evil_outside_dir")  # outside test_runs/
        now = datetime.now(UTC).isoformat()
        crafted = Drill(
            id=crafted_drill_id,
            source_id=source_id,
            scan_id=None,
            manifest_id=None,
            status="COMPLETE",
            test_dir=crafted_test_dir,
            started_at=now,
            finished_at=now,
        )
        db.add(crafted)
        db.commit()

        import json as _json
        r2 = client.request(
            "DELETE",
            f"/api/v1/drills/{crafted_drill_id}",
            data=_json.dumps({"confirm": True}),
            headers={"Content-Type": "application/json"},
        )
        # Must be rejected — the directory is not inside test_runs/
        assert r2.status_code == 422
        assert "cleanup refused" in r2.json()["detail"].lower()


class TestDrillManifestLoadError:
    def test_tampered_manifest_surfaces_error_detail_on_drill(self, client, demo_source_dir):
        """
        A drill run against a tampered manifest must record the manifest load
        failure in drill.error_detail, not silently produce all-UNKNOWN items.
        """
        # Register, scan, create manifest
        r = client.post("/api/v1/sources/local", json={"name": "Tamper Drill", "root_path": str(demo_source_dir)})
        source_id = r.json()["id"]
        client.post(f"/api/v1/sources/{source_id}/scan")
        r = client.get(f"/api/v1/sources/{source_id}/items")
        items = r.json()["items"]
        scan_id = items[0]["scan_id"]
        item_ids = [i["id"] for i in items]

        r = client.post("/api/v1/manifests", json={
            "source_id": source_id, "scan_id": scan_id, "name": "M"
        })
        manifest = r.json()
        manifest_id = manifest["id"]

        # Tamper with manifest file (change bytes, so self-digest no longer matches)
        from app.config import get_settings

        file_path = get_settings().manifests_dir / f"{manifest_id}.json"
        original = file_path.read_bytes()
        file_path.write_bytes(original + b"\n# tampered")

        # Run drill with tampered manifest
        r = client.post("/api/v1/drills", json={
            "source_id": source_id,
            "scan_id": scan_id,
            "item_ids": item_ids,
            "manifest_id": manifest_id,
        })
        drill_id = r.json()["drill_id"]

        r2 = client.get(f"/api/v1/drills/{drill_id}")
        body = r2.json()

        # error_detail must mention the manifest failure
        assert body["error_detail"] is not None
        assert "manifest" in body["error_detail"].lower()

        # All items should be UNKNOWN (no trusted reference available)
        statuses = {i["status"] for i in body["drill_items"]}
        assert statuses == {"UNKNOWN"}, f"Expected only UNKNOWN, got {statuses}"


class TestFileSizeLimit:
    def test_file_exceeding_size_limit_marked_error(self, client, tmp_path, monkeypatch):
        """Files larger than MAX_FILE_SIZE_BYTES must be marked ERROR, not copied."""
        # Set a very small limit
        monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "10")
        from app.config import get_settings
        get_settings.cache_clear()

        src = tmp_path / "bigsrc"
        src.mkdir()
        big_file = src / "big.bin"
        big_file.write_bytes(b"X" * 100)  # 100 bytes > 10 byte limit

        r = client.post("/api/v1/sources/local", json={"name": "Big File", "root_path": str(src)})
        source_id = r.json()["id"]
        client.post(f"/api/v1/sources/{source_id}/scan")
        r = client.get(f"/api/v1/sources/{source_id}/items")
        items = r.json()["items"]
        scan_id = items[0]["scan_id"]
        item_ids = [i["id"] for i in items]

        r = client.post("/api/v1/drills", json={
            "source_id": source_id,
            "scan_id": scan_id,
            "item_ids": item_ids,
        })
        drill_id = r.json()["drill_id"]
        r2 = client.get(f"/api/v1/drills/{drill_id}")
        body = r2.json()
        statuses = [i["status"] for i in body["drill_items"]]
        assert all(s == "ERROR" for s in statuses), f"Expected ERROR, got {statuses}"
        # Verify no files were copied to test dir
        from app.config import get_settings

        test_dir = get_settings().test_runs_dir / drill_id
        copied_files = list(test_dir.rglob("*"))
        assert all(not f.is_file() for f in copied_files), "No files should be copied when size limit exceeded"

        # Restore settings
        get_settings.cache_clear()
