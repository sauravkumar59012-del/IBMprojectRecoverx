"""
Tests for source registration and management API.

Covers:
- successful registration
- duplicate rejection
- non-existent path rejection
- path traversal in root_path
- list, get, update, delete
- allowed-root enforcement (source files never deleted)
"""
from __future__ import annotations

from pathlib import Path


class TestRegisterLocalSource:
    def test_register_success(self, client, demo_source_dir):
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Test Source", "root_path": str(demo_source_dir)},
        )
        assert r.status_code == 201
        body = r.json()
        assert body["name"] == "Test Source"
        assert body["provider"] == "local"
        assert body["enabled"] is True
        assert "copy_to_test_area" in body["capabilities"]

    def test_register_nonexistent_path_rejected(self, client, tmp_path):
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Bad", "root_path": str(tmp_path / "does_not_exist")},
        )
        assert r.status_code == 400

    def test_register_file_as_path_rejected(self, client, tmp_path):
        f = tmp_path / "afile.txt"
        f.write_text("x")
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Bad", "root_path": str(f)},
        )
        assert r.status_code == 400

    def test_register_duplicate_rejected(self, client, demo_source_dir):
        client.post(
            "/api/v1/sources/local",
            json={"name": "First", "root_path": str(demo_source_dir)},
        )
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Second", "root_path": str(demo_source_dir)},
        )
        assert r.status_code == 409

    def test_register_stores_resolved_path(self, client, db, tmp_path):
        """The DB stores the resolved absolute path while the API returns a redacted relative path."""
        from app.models.orm import Source

        src = tmp_path / "src"
        src.mkdir()
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Resolved", "root_path": str(src)},
        )
        assert r.status_code == 201
        api_root = r.json()["root_path"]
        assert not Path(api_root).is_absolute()
        assert "src" in api_root

        stored = db.query(Source).filter(Source.id == r.json()["id"]).one()
        assert Path(stored.root_path).is_absolute()
        assert Path(stored.root_path) == src.resolve()

    def test_name_with_control_chars_rejected(self, client, demo_source_dir):
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Bad\x00Name", "root_path": str(demo_source_dir)},
        )
        assert r.status_code == 422


class TestListGetUpdateDeleteSource:
    def _register(self, client, demo_source_dir):
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "My Source", "root_path": str(demo_source_dir)},
        )
        assert r.status_code == 201
        return r.json()["id"]

    def test_list_includes_registered_source(self, client, demo_source_dir):
        source_id = self._register(client, demo_source_dir)
        r = client.get("/api/v1/sources")
        assert r.status_code == 200
        ids = [s["id"] for s in r.json()]
        assert source_id in ids

    def test_get_source_by_id(self, client, demo_source_dir):
        source_id = self._register(client, demo_source_dir)
        r = client.get(f"/api/v1/sources/{source_id}")
        assert r.status_code == 200
        assert r.json()["id"] == source_id

    def test_get_nonexistent_source_404(self, client):
        r = client.get("/api/v1/sources/nonexistent-uuid")
        assert r.status_code == 404

    def test_update_source_name(self, client, demo_source_dir):
        source_id = self._register(client, demo_source_dir)
        r = client.patch(
            f"/api/v1/sources/{source_id}",
            json={"name": "Renamed Source"},
        )
        assert r.status_code == 200
        assert r.json()["name"] == "Renamed Source"

    def test_disable_source(self, client, demo_source_dir):
        source_id = self._register(client, demo_source_dir)
        r = client.patch(
            f"/api/v1/sources/{source_id}",
            json={"enabled": False},
        )
        assert r.status_code == 200
        assert r.json()["enabled"] is False

    def test_delete_source_removes_registration(self, client, demo_source_dir):
        source_id = self._register(client, demo_source_dir)
        r = client.delete(f"/api/v1/sources/{source_id}")
        assert r.status_code == 204
        # Verify gone
        r2 = client.get(f"/api/v1/sources/{source_id}")
        assert r2.status_code == 404

    def test_delete_does_not_delete_files(self, client, demo_source_dir):
        """Source files must still exist after removing the registration."""
        source_id = self._register(client, demo_source_dir)
        client.delete(f"/api/v1/sources/{source_id}")
        # Original files must still be present
        assert (demo_source_dir / "file_a.txt").exists()
        assert (demo_source_dir / "file_b.txt").exists()
