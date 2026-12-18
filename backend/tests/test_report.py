"""Tests for report export (JSON and CSV)."""
from __future__ import annotations

import csv
import io
import json


def _full_drill(client, source_dir):
    """Register, scan, drill, return drill_id."""
    r = client.post("/api/v1/sources/local", json={"name": "R Source", "root_path": str(source_dir)})
    source_id = r.json()["id"]
    client.post(f"/api/v1/sources/{source_id}/scan")
    r = client.get(f"/api/v1/sources/{source_id}/items")
    items = r.json()["items"]
    scan_id = items[0]["scan_id"]
    item_ids = [i["id"] for i in items]
    r = client.post("/api/v1/drills", json={"source_id": source_id, "scan_id": scan_id, "item_ids": item_ids})
    return r.json()["drill_id"]


class TestReports:
    def test_report_created_after_drill(self, client, demo_source_dir):
        drill_id = _full_drill(client, demo_source_dir)
        r = client.get("/api/v1/reports")
        assert r.status_code == 200
        drill_ids = [rep["drill_id"] for rep in r.json()["reports"]]
        assert drill_id in drill_ids

    def test_export_json_valid(self, client, demo_source_dir):
        drill_id = _full_drill(client, demo_source_dir)
        # Get report id
        r = client.get("/api/v1/reports")
        report_id = next(rep["id"] for rep in r.json()["reports"] if rep["drill_id"] == drill_id)

        r2 = client.get(f"/api/v1/reports/{report_id}/export?format=json")
        assert r2.status_code == 200
        # Must be valid JSON
        data = json.loads(r2.content)
        assert "drill" in data
        assert "items" in data
        assert "limitations" in data
        # Limitations present and non-empty
        assert len(data["limitations"]) > 0

    def test_export_csv_valid(self, client, demo_source_dir):
        drill_id = _full_drill(client, demo_source_dir)
        r = client.get("/api/v1/reports")
        report_id = next(rep["id"] for rep in r.json()["reports"] if rep["drill_id"] == drill_id)

        r2 = client.get(f"/api/v1/reports/{report_id}/export?format=csv")
        assert r2.status_code == 200
        # Must be valid CSV with expected headers
        reader = csv.DictReader(io.StringIO(r2.text))
        rows = list(reader)
        assert len(rows) > 0
        assert "relative_path" in reader.fieldnames
        assert "status" in reader.fieldnames
        assert "source_hash" in reader.fieldnames
        assert "restored_hash" in reader.fieldnames

    def test_export_invalid_format_rejected(self, client, demo_source_dir):
        drill_id = _full_drill(client, demo_source_dir)
        r = client.get("/api/v1/reports")
        report_id = next(rep["id"] for rep in r.json()["reports"] if rep["drill_id"] == drill_id)

        r2 = client.get(f"/api/v1/reports/{report_id}/export?format=xml")
        assert r2.status_code == 422

    def test_report_not_found_404(self, client):
        r = client.get("/api/v1/reports/no-such-id")
        assert r.status_code == 404
