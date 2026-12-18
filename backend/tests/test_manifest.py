"""Tests for manifest creation, self-digest verification, and tamper detection."""
from __future__ import annotations

import json
from pathlib import Path


def _register_and_scan(client, source_dir):
    r = client.post("/api/v1/sources/local", json={"name": "M Source", "root_path": str(source_dir)})
    source_id = r.json()["id"]
    client.post(f"/api/v1/sources/{source_id}/scan")
    r = client.get(f"/api/v1/sources/{source_id}/items")
    scan_id = r.json()["items"][0]["scan_id"]
    return source_id, scan_id


class TestManifest:
    def test_create_manifest_from_scan(self, client, demo_source_dir):
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/manifests",
            json={"source_id": source_id, "scan_id": scan_id, "name": "Test Manifest"},
        )
        assert r.status_code == 201
        body = r.json()
        assert body["entry_count"] >= 3
        assert len(body["self_digest"]) == 64  # SHA-256 hex

    def test_create_manifest_stores_self_digest(self, client, demo_source_dir):
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        r = client.post(
            "/api/v1/manifests",
            json={"source_id": source_id, "scan_id": scan_id, "name": "M"},
        )
        manifest = r.json()
        assert manifest["file_path"] == f"manifests/{manifest['id']}.json"
        # Resolve internal managed file path from settings and verify self_digest
        from app.config import get_settings
        from app.core.hashing import hash_file

        file_path = get_settings().manifests_dir / f"{manifest['id']}.json"
        assert file_path.exists()
        assert hash_file(file_path) == manifest["self_digest"]

    def test_list_manifests(self, client, demo_source_dir):
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M1"})
        client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M2"})
        r = client.get("/api/v1/manifests")
        assert r.status_code == 200
        assert len(r.json()) >= 2

    def test_get_manifest_by_id(self, client, demo_source_dir):
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        r = client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M"})
        manifest_id = r.json()["id"]
        r2 = client.get(f"/api/v1/manifests/{manifest_id}")
        assert r2.status_code == 200
        assert r2.json()["id"] == manifest_id

    def test_tampered_manifest_rejected_during_coverage(self, client, demo_source_dir):
        """Modifying the manifest file after creation should cause coverage check to fail."""
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        r = client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M"})
        manifest = r.json()
        from app.config import get_settings

        file_path = get_settings().manifests_dir / f"{manifest['id']}.json"

        # Tamper with the manifest file
        data = json.loads(file_path.read_text())
        data["entries"][0]["sha256"] = "00" * 32  # corrupt first entry
        file_path.write_text(json.dumps(data))

        # Coverage check should detect tampered manifest and reject it
        r2 = client.post(
            "/api/v1/coverage/check",
            json={"source_id": source_id, "manifest_id": manifest["id"]},
        )
        assert r2.status_code == 422
        assert "tampered" in r2.json()["detail"].lower() or "integrity" in r2.json()["detail"].lower()

    def test_manifest_wrong_source_rejected(self, client, demo_source_dir, tmp_path):
        source_id, scan_id = _register_and_scan(client, demo_source_dir)
        # Register a second source
        src2 = tmp_path / "src2"
        src2.mkdir()
        (src2 / "x.txt").write_text("x")
        r2 = client.post("/api/v1/sources/local", json={"name": "S2", "root_path": str(src2)})
        source_id2 = r2.json()["id"]

        # Create manifest for source1
        r = client.post("/api/v1/manifests", json={"source_id": source_id, "scan_id": scan_id, "name": "M"})
        manifest_id = r.json()["id"]

        # Try to use manifest of source1 for source2 → should fail
        r3 = client.post(
            "/api/v1/coverage/check",
            json={"source_id": source_id2, "manifest_id": manifest_id},
        )
        assert r3.status_code == 422
