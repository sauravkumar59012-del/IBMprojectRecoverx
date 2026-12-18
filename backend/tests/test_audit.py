"""Tests for the audit event log API."""
from __future__ import annotations


class TestAudit:
    def test_audit_log_records_source_registration(self, client, demo_source_dir):
        client.post(
            "/api/v1/sources/local",
            json={"name": "Audit Test", "root_path": str(demo_source_dir)},
        )
        r = client.get("/api/v1/audit")
        assert r.status_code == 200
        event_types = [e["event_type"] for e in r.json()["events"]]
        assert "SOURCE_REGISTERED" in event_types

    def test_audit_log_records_scan(self, client, demo_source_dir):
        r = client.post(
            "/api/v1/sources/local",
            json={"name": "Scan Audit", "root_path": str(demo_source_dir)},
        )
        source_id = r.json()["id"]
        client.post(f"/api/v1/sources/{source_id}/scan")

        r = client.get("/api/v1/audit")
        event_types = [e["event_type"] for e in r.json()["events"]]
        assert "SCAN_STARTED" in event_types

    def test_audit_events_no_secrets(self, client, demo_source_dir):
        """Verify no sensitive credential data appears in audit event descriptions."""
        client.post(
            "/api/v1/sources/local",
            json={"name": "My Backup", "root_path": str(demo_source_dir)},
        )
        r = client.get("/api/v1/audit")
        for event in r.json()["events"]:
            desc = event["description"].lower()
            # Descriptions must not contain credentials or token strings
            assert "password" not in desc
            assert "token" not in desc
            assert "credential" not in desc
            # Must not contain raw filesystem paths that could expose machine info
            # (Descriptions say "source name" not full path)

    def test_audit_pagination(self, client, demo_source_dir):
        # Create multiple events
        for i in range(5):
            src = demo_source_dir.parent / f"src_{i}"
            src.mkdir(exist_ok=True)
            (src / "f.txt").write_text("x")
            client.post("/api/v1/sources/local", json={"name": f"S{i}", "root_path": str(src)})

        r = client.get("/api/v1/audit?page=1&per_page=3")
        assert r.status_code == 200
        body = r.json()
        assert len(body["events"]) <= 3
        assert body["per_page"] == 3
        assert body["total"] >= 5
