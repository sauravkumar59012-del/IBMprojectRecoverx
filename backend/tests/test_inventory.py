"""
Tests for inventory scan API.

Covers:
- successful scan trigger (202)
- scan discovers files
- disabled source scan rejected
"""
from __future__ import annotations

import time


def _register_source(client, path):
    r = client.post(
        "/api/v1/sources/local",
        json={"name": "Scan Source", "root_path": str(path)},
    )
    assert r.status_code == 201
    return r.json()["id"]


class TestInventoryScan:
    def test_trigger_scan_returns_202(self, client, demo_source_dir):
        source_id = _register_source(client, demo_source_dir)
        r = client.post(f"/api/v1/sources/{source_id}/scan")
        assert r.status_code == 202
        body = r.json()
        assert "task_id" in body
        assert "scan_id" in body
        assert body["status"] == "PENDING"

    def test_disabled_source_scan_rejected(self, client, demo_source_dir):
        source_id = _register_source(client, demo_source_dir)
        client.patch(f"/api/v1/sources/{source_id}", json={"enabled": False})
        r = client.post(f"/api/v1/sources/{source_id}/scan")
        assert r.status_code == 422

    def test_scan_nonexistent_source_404(self, client):
        r = client.post("/api/v1/sources/no-such-source/scan")
        assert r.status_code == 404

    def test_items_available_after_scan(self, client, demo_source_dir):
        """
        The TestClient runs background tasks synchronously, so items should be
        available immediately after the scan endpoint returns.
        """
        source_id = _register_source(client, demo_source_dir)
        client.post(f"/api/v1/sources/{source_id}/scan")

        r = client.get(f"/api/v1/sources/{source_id}/items")
        assert r.status_code == 200
        body = r.json()
        assert body["total"] >= 3  # file_a, file_b, subdir/nested

    def test_items_contain_expected_paths(self, client, demo_source_dir):
        source_id = _register_source(client, demo_source_dir)
        client.post(f"/api/v1/sources/{source_id}/scan")

        r = client.get(f"/api/v1/sources/{source_id}/items")
        paths = [i["relative_path"] for i in r.json()["items"]]
        assert "file_a.txt" in paths
        assert "file_b.txt" in paths
        assert "subdir/nested.txt" in paths

    def test_items_search_filter(self, client, demo_source_dir):
        source_id = _register_source(client, demo_source_dir)
        client.post(f"/api/v1/sources/{source_id}/scan")

        r = client.get(f"/api/v1/sources/{source_id}/items?search=nested")
        assert r.status_code == 200
        items = r.json()["items"]
        assert all("nested" in i["relative_path"] for i in items)

    def test_items_pagination(self, client, demo_source_dir):
        source_id = _register_source(client, demo_source_dir)
        client.post(f"/api/v1/sources/{source_id}/scan")

        r = client.get(f"/api/v1/sources/{source_id}/items?page=1&per_page=2")
        assert r.status_code == 200
        body = r.json()
        assert len(body["items"]) <= 2
        assert body["per_page"] == 2
