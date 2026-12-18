"""
RECOVERX — Phase 2 Integration Test
Runs the complete workflow end-to-end against the live backend at http://127.0.0.1:8000

Steps:
  1. Health check
  2. Register a local backup source
  3. Trigger a scan
  4. Poll scan to completion
  5. List inventory items
  6. Create a manifest from the scan
  7. Check coverage
  8. Start a recovery drill
  9. Poll drill to completion
  10. Verify SHA-256 results
  11. View report
  12. Export JSON + CSV reports
  13. View audit log
  14. Cleanup drill artifacts
  15. Remove source (cleanup)

Safe: uses a synthetic temp folder only. Never touches user data.
"""
import json
import os
import sys
import time
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8000/api/v1"
PASS_ICON = "PASS"
FAIL_ICON = "FAIL"
results = []


# ── Helpers ────────────────────────────────────────────────────────────────────

def req(method: str, path: str, body=None, accept="application/json"):
    url = f"{BASE}/{path.lstrip('/')}"
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": accept}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req_ = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req_) as resp:
            raw = resp.read()
            if accept == "application/json" or resp.headers.get_content_type() == "application/json":
                return resp.status, json.loads(raw) if raw else None
            return resp.status, raw.decode()
    except urllib.error.HTTPError as e:
        body_bytes = e.read()
        try:
            return e.code, json.loads(body_bytes)
        except Exception:
            return e.code, body_bytes.decode()


def check(label: str, condition: bool, detail: str = ""):
    icon = PASS_ICON if condition else FAIL_ICON
    status = "PASS" if condition else "FAIL"
    msg = f"  {icon} {label}"
    if detail:
        msg += f"  [{detail}]"
    print(msg)
    results.append((label, condition, detail))
    return condition


def assert_check(label: str, condition: bool, detail: str = ""):
    if not check(label, condition, detail):
        print(f"\n  FATAL: {label} failed. Aborting.")
        sys.exit(1)
    return True


def poll(method: str, path: str, done_fn, max_wait=20, interval=0.5):
    """Poll until done_fn(response_body) returns True or timeout."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        status, body = req(method, path)
        if status == 200 and done_fn(body):
            return status, body
        time.sleep(interval)
    return status, body


# ── Create a temporary synthetic test folder ──────────────────────────────────

tmp_dir = tempfile.mkdtemp(prefix="recoverx_integration_")
(Path(tmp_dir) / "file_a.txt").write_text("alpha backup content")
(Path(tmp_dir) / "file_b.json").write_text('{"key": "value", "count": 42}')
subdir = Path(tmp_dir) / "subdir"
subdir.mkdir()
(subdir / "nested.csv").write_text("id,name\n1,test\n2,integration")
print(f"\nTest folder: {tmp_dir}")
print(f"  - file_a.txt")
print(f"  - file_b.json")
print(f"  - subdir/nested.csv\n")

print("=" * 60)
print("RECOVERX Phase 2 Integration Test")
print("=" * 60)

# ── 1. Health check ───────────────────────────────────────────────────────────
print("\n[1] Health Check")
status, body = req("GET", "health")
assert_check("GET /health returns 200", status == 200)
assert_check("health.status == 'ok'", body.get("status") == "ok")
check("health.version present", bool(body.get("version")), body.get("version", ""))

# ── 2. Register source ────────────────────────────────────────────────────────
print("\n[2] Register Local Source")
status, body = req("POST", "sources/local", {"name": "Integration Test Backup", "root_path": tmp_dir})
assert_check("POST /sources/local returns 201", status == 201)
assert_check("source.id present", bool(body.get("id")))
source_id = body["id"]
check("source.name correct", body.get("name") == "Integration Test Backup")
check("source.provider == 'local'", body.get("provider") == "local")
check("source.enabled == True", body.get("enabled") is True)
check("source.capabilities includes list_items", "list_items" in body.get("capabilities", []))
check("source.capabilities includes copy_to_test_area", "copy_to_test_area" in body.get("capabilities", []))
# Backend redacts absolute host paths — verify safe relative identifier is returned
from pathlib import Path as _Path
check("source.root_path is redacted (not absolute)",
      not _Path(body.get("root_path", "")).is_absolute()
      and _Path(tmp_dir).name in body.get("root_path", ""))

# ── 2b. List sources ──────────────────────────────────────────────────────────
print("\n[2b] List Sources")
status, body = req("GET", "sources")
check("GET /sources returns 200", status == 200)
check("source appears in list", any(s["id"] == source_id for s in body))

# ── 3. Trigger scan ───────────────────────────────────────────────────────────
print("\n[3] Trigger Scan")
status, body = req("POST", f"sources/{source_id}/scan")
assert_check("POST /sources/{id}/scan returns 202", status == 202)
assert_check("scan_id present", bool(body.get("scan_id")))
scan_id = body["scan_id"]
task_id = body["task_id"]
check("task status is PENDING", body.get("status") == "PENDING")

# ── 4. Poll scan ──────────────────────────────────────────────────────────────
print("\n[4] Poll Scan to Completion")
time.sleep(2)  # let background task run
status, scan = req("GET", f"sources/{source_id}/scans/{scan_id}")
assert_check("GET scan returns 200", status == 200)
# Poll up to 10 more seconds
deadline = time.time() + 10
while scan.get("status") not in ("COMPLETE", "ERROR") and time.time() < deadline:
    time.sleep(0.5)
    _, scan = req("GET", f"sources/{source_id}/scans/{scan_id}")
assert_check("scan.status == COMPLETE", scan.get("status") == "COMPLETE",
             f"got: {scan.get('status')}, error: {scan.get('error_detail')}")
check("scan.item_count == 3", scan.get("item_count") == 3,
      f"got {scan.get('item_count')}")

# ── 5. List inventory ─────────────────────────────────────────────────────────
print("\n[5] List Inventory")
status, body = req("GET", f"sources/{source_id}/items?scan_id={scan_id}")
assert_check("GET /items returns 200", status == 200)
assert_check("items.total == 3", body.get("total") == 3, f"got {body.get('total')}")
items = body["items"]
item_ids = [i["id"] for i in items]
assert_check("item_ids non-empty", len(item_ids) > 0)
check("all items have relative_path", all(i.get("relative_path") for i in items))
check("all items have size_bytes", all(isinstance(i.get("size_bytes"), int) for i in items))
check("all items have content_available", all(i.get("content_available") for i in items))
check("scan_id matches for all items", all(i.get("scan_id") == scan_id for i in items))
# Check search filter
status, body = req("GET", f"sources/{source_id}/items?search=nested")
check("search filter works", body.get("total", 0) == 1, f"got {body.get('total')}")

# ── 6. Create manifest ────────────────────────────────────────────────────────
print("\n[6] Create Manifest")
status, body = req("POST", "manifests", {"source_id": source_id, "scan_id": scan_id, "name": "Integration Manifest v1"})
assert_check("POST /manifests returns 201", status == 201)
assert_check("manifest.id present", bool(body.get("id")))
manifest_id = body["id"]
check("manifest.name correct", body.get("name") == "Integration Manifest v1")
check("manifest.entry_count == 3", body.get("entry_count") == 3,
      f"got {body.get('entry_count')}")
check("manifest.self_digest present", bool(body.get("self_digest")))
# List manifests
status, body = req("GET", f"manifests?source_id={source_id}")
check("GET /manifests lists manifest", any(m["id"] == manifest_id for m in body))

# ── 7. Coverage check ─────────────────────────────────────────────────────────
print("\n[7] Coverage Check")
status, body = req("POST", "coverage/check", {"source_id": source_id, "manifest_id": manifest_id})
assert_check("POST /coverage/check returns 200", status == 200)
check("coverage.total_in_manifest == 3", body.get("total_in_manifest") == 3,
      f"got {body.get('total_in_manifest')}")
check("coverage.present == 3", body.get("present") == 3,
      f"got {body.get('present')}")
check("coverage.missing == 0", body.get("missing") == 0,
      f"got {body.get('missing')}")
check("coverage.items has 3 entries", len(body.get("items", [])) == 3)
check("all coverage items PRESENT",
      all(i["status"] == "PRESENT" for i in body.get("items", [])))

# ── 8. Start recovery drill ───────────────────────────────────────────────────
print("\n[8] Start Recovery Drill")
drill_payload = {
    "source_id": source_id,
    "scan_id": scan_id,
    "item_ids": item_ids,
    "manifest_id": manifest_id,
}
status, body = req("POST", "drills", drill_payload)
assert_check("POST /drills returns 202", status == 202)
assert_check("drill_id present", bool(body.get("drill_id")))
drill_id = body["drill_id"]
check("drill status PENDING", body.get("status") == "PENDING")
check("test_dir present", bool(body.get("test_dir")))

# ── 9. Poll drill to completion ───────────────────────────────────────────────
print("\n[9] Poll Drill to Completion")
time.sleep(3)
terminal = {"COMPLETE", "PARTIAL", "ERROR"}
status, drill = req("GET", f"drills/{drill_id}")
assert_check("GET /drills/{id} returns 200", status == 200)
deadline = time.time() + 20
while drill.get("status") not in terminal and time.time() < deadline:
    time.sleep(0.5)
    _, drill = req("GET", f"drills/{drill_id}")
assert_check("drill reaches terminal state",
             drill.get("status") in terminal,
             f"got: {drill.get('status')}")
check("drill status is COMPLETE (not ERROR)",
      drill.get("status") == "COMPLETE",
      f"got: {drill.get('status')}, detail: {drill.get('error_detail')}")

# ── 10. Verify SHA-256 results ────────────────────────────────────────────────
print("\n[10] Verify SHA-256 Results")
check("total_files == 3", drill.get("total_files") == 3,
      f"got {drill.get('total_files')}")
check("pass_count == 3 (manifest provided)",
      drill.get("pass_count") == 3,
      f"got {drill.get('pass_count')}, fail={drill.get('fail_count')}, unknown={drill.get('unknown_count')}")
check("fail_count == 0", drill.get("fail_count") == 0,
      f"got {drill.get('fail_count')}")
check("unknown_count == 0", drill.get("unknown_count") == 0,
      f"got {drill.get('unknown_count')}")
check("bytes_restored > 0", drill.get("bytes_restored", 0) > 0,
      f"got {drill.get('bytes_restored')}")
# Verify per-file drill_items
items_out = drill.get("drill_items", [])
check("drill_items count == 3", len(items_out) == 3, f"got {len(items_out)}")
for item in items_out:
    check(f"  item '{item['relative_path']}' status=PASS",
          item.get("status") == "PASS",
          f"status={item.get('status')}")
    check(f"  item '{item['relative_path']}' has source_hash",
          bool(item.get("source_hash")))
    check(f"  item '{item['relative_path']}' has restored_hash",
          bool(item.get("restored_hash")))
    check(f"  item '{item['relative_path']}' hashes match",
          item.get("source_hash") == item.get("restored_hash"))

# ── 11. View report ───────────────────────────────────────────────────────────
print("\n[11] View Report")
status, body = req("GET", "reports")
assert_check("GET /reports returns 200", status == 200)
check("at least 1 report", body.get("total", 0) >= 1)
report_list = body.get("reports", [])
# Find the report for this drill
report = next((r for r in report_list if r.get("drill_id") == drill_id), None)
assert_check("report for this drill exists", report is not None)
report_id = report["id"]
# Get report detail
status, rep_detail = req("GET", f"reports/{report_id}")
assert_check("GET /reports/{id} returns 200", status == 200)
check("report.id correct", rep_detail.get("id") == report_id)
check("report.drill_id correct", rep_detail.get("drill_id") == drill_id)

# ── 12. Export reports ────────────────────────────────────────────────────────
print("\n[12] Export Reports")
# Export JSON
status, json_content = req("GET", f"reports/{report_id}/export?format=json", accept="*/*")
check("GET /reports/{id}/export?format=json returns 200", status == 200)
check("JSON export is non-empty", bool(json_content))
# req() already decoded the JSON response body into a dict (application/json content-type)
if isinstance(json_content, dict):
    parsed = json_content
else:
    try:
        parsed = json.loads(json_content)
    except Exception as e:
        parsed = None
        check("JSON export is valid JSON", False, str(e))
if parsed is not None:
    check("JSON export is valid JSON", True)
    check("JSON export has report_id", parsed.get("report_id") == report_id)
    check("JSON export has drill.id", parsed.get("drill", {}).get("id") == drill_id)
    check("JSON export has items array", isinstance(parsed.get("items"), list))
    check("JSON export items count == 3", len(parsed.get("items", [])) == 3,
          f"got {len(parsed.get('items', []))}")
# Export CSV
status, csv_content = req("GET", f"reports/{report_id}/export?format=csv", accept="*/*")
check("GET /reports/{id}/export?format=csv returns 200", status == 200)
check("CSV export is non-empty", bool(csv_content))
check("CSV export has header row", csv_content.startswith("relative_path") or "relative_path" in csv_content.split("\n")[0])
check("CSV export has 3 data rows", len([l for l in csv_content.strip().split("\n") if l]) >= 4)  # header + 3 rows

# ── 13. Audit log ─────────────────────────────────────────────────────────────
print("\n[13] Audit Log")
status, body = req("GET", "audit")
assert_check("GET /audit returns 200", status == 200)
check("audit.total > 0", body.get("total", 0) > 0, f"got {body.get('total')}")
events = body.get("events", [])
event_types = [e["event_type"] for e in events]
check("SOURCE_REGISTERED event present",
      any("SOURCE" in t for t in event_types),
      str(event_types[:5]))
check("audit events have created_at", all(e.get("created_at") for e in events))
check("audit events have description", all(e.get("description") for e in events))

# ── 14. Cleanup drill artifacts ───────────────────────────────────────────────
print("\n[14] Cleanup Drill Artifacts")
status, body = req("DELETE", f"drills/{drill_id}", {"confirm": True})
assert_check("DELETE /drills/{id} with confirm=True returns 200", status == 200)
check("deleted_paths non-empty", len(body.get("deleted_paths", [])) > 0,
      f"got {len(body.get('deleted_paths', []))}")
check("freed_bytes > 0", body.get("freed_bytes", 0) > 0,
      f"got {body.get('freed_bytes')}")

# ── 15. Remove source ─────────────────────────────────────────────────────────
print("\n[15] Remove Source (cleanup)")
status, _ = req("DELETE", f"sources/{source_id}")
assert_check("DELETE /sources/{id} returns 204", status == 204)
# Verify it's gone
status, _ = req("GET", f"sources/{source_id}")
check("source returns 404 after removal", status == 404)

# ── CORS check ────────────────────────────────────────────────────────────────
print("\n[16] CORS Headers")
cors_req = urllib.request.Request(
    f"{BASE}/health",
    headers={"Origin": "http://localhost:5173", "Accept": "application/json"},
    method="GET"
)
try:
    with urllib.request.urlopen(cors_req) as resp:
        acao = resp.headers.get("Access-Control-Allow-Origin", "")
        check("CORS allows http://localhost:5173",
              acao == "http://localhost:5173",
              f"got: '{acao}'")
except Exception as e:
    check("CORS check", False, str(e))

# ── 415 Content-Type enforcement ──────────────────────────────────────────────
print("\n[17] Content-Type Enforcement")
bad_req = urllib.request.Request(
    f"{BASE}/sources/local",
    data=b"name=test&root_path=/tmp",
    headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    method="POST"
)
try:
    with urllib.request.urlopen(bad_req) as resp:
        check("Form POST rejected with 415", False, f"got {resp.status}")
except urllib.error.HTTPError as e:
    check("Form POST rejected with 415", e.code == 415, f"got {e.code}")

# ── Summary ───────────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
passed = sum(1 for _, ok, _ in results if ok)
failed = sum(1 for _, ok, _ in results if not ok)
print(f"Integration Test Results: {passed} passed, {failed} failed")
print("=" * 60)

if failed:
    print("\nFailed checks:")
    for label, ok, detail in results:
        if not ok:
            print(f"  {FAIL_ICON} {label}  [{detail}]")
    sys.exit(1)
else:
    print("\nAll checks passed.")
    sys.exit(0)
