"""
RECOVERX — Deterministic Demo Execution Script.

Runs the complete RECOVERX demonstration workflow against a live backend:
  1. Calls reset_demo_filesystem() + registers `data/demo/` via API.
  2. Triggers an inventory scan and polls until COMPLETE.
  3. Imports `data/manifests/demo_manifest.json` via API.
  4. Runs a coverage check and prints PRESENT / MISSING / METADATA_DIFFER / EXTRA.
  5. Initiates an isolated recovery drill for all discovered demo files and polls.
  6. Prints a formatted per-file summary showing PASS / FAIL / UNKNOWN / ERROR.
  7. Exports the report as JSON to `data/reports/` and prints the relative path.
  8. Optionally cleans up test artifacts (disabled by default unless --cleanup).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

from reset_demo import (
    DEMO_SOURCE_NAME,
    DemoPathSafetyError,
    get_project_root,
    register_demo_source_via_api,
    reset_demo_filesystem,
)


def _request(base_url: str, method: str, path: str, body=None, expect_json: bool = True):
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    if not url.startswith(("http://", "https://")):
        raise ValueError("API URL must use http:// or https:// scheme.")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json" if expect_json else "*/*"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            raw = resp.read()
            if resp.status == 204 or not raw:
                return resp.status, None
            text = raw.decode("utf-8")
            return resp.status, (json.loads(text) if expect_json else text)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        hint = ""
        if exc.code in (404, 405):
            hint = (
                " (Hint: ensure the running RECOVERX backend is up-to-date and restarted "
                "from recoverx/backend so /api/v1/manifests/import is registered.)"
            )
        raise RuntimeError(f"HTTP {exc.code} on {method} {path}: {detail}{hint}") from exc


def _poll(check_fn, timeout_seconds: float = 30.0, interval: float = 0.25):
    deadline = time.time() + timeout_seconds
    last = None
    while time.time() < deadline:
        done, last = check_fn()
        if done:
            return last
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for async task; last state={last}")


def run_demo(api_base_url: str, cleanup: bool = False) -> dict:
    root = get_project_root()

    # 1. Reset demo files & manifest
    demo_dir, manifest_path = reset_demo_filesystem(root)
    print("[1/7] Demo dataset reset under data/demo")

    # Verify backend is reachable
    st, health = _request(api_base_url, "GET", "health")
    if st != 200 or health.get("status") != "ok":
        raise RuntimeError(f"Backend health check failed: {health}")

    # 2. Register demo source
    source_id = register_demo_source_via_api(api_base_url, demo_dir)
    if not source_id:
        raise RuntimeError(
            f"Could not register demo source via {api_base_url}. "
            "Ensure RECOVERX backend is running and RECOVERX_ALLOWED_ROOTS permits data/demo."
        )
    print(f"[2/7] Registered source '{DEMO_SOURCE_NAME}' (id={source_id})")

    # 3. Trigger inventory scan and poll until COMPLETE
    _, scan_task = _request(api_base_url, "POST", f"sources/{source_id}/scan")
    scan_id = scan_task["scan_id"]

    def _check_scan():
        _, scan = _request(api_base_url, "GET", f"sources/{source_id}/scans/{scan_id}")
        return scan["status"] in ("COMPLETE", "ERROR"), scan

    scan_out = _poll(_check_scan)
    if scan_out["status"] != "COMPLETE":
        raise RuntimeError(f"Demo scan failed: {scan_out.get('error_detail')}")
    print(f"[3/7] Inventory scan COMPLETE: {scan_out['item_count']} item(s) discovered")

    # Fetch all scanned items
    _, inv = _request(api_base_url, "GET", f"sources/{source_id}/items?per_page=200")
    items = inv["items"]
    item_ids = [i["id"] for i in items]

    # 4. Import trusted reference manifest & run coverage check
    manifest_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    _, man = _request(
        api_base_url,
        "POST",
        "manifests/import",
        {
            "source_id": source_id,
            "name": "Demo Reference Manifest",
            "entries": manifest_doc["entries"],
        },
    )
    manifest_id = man["id"]
    _, coverage = _request(
        api_base_url,
        "POST",
        "coverage/check",
        {"source_id": source_id, "manifest_id": manifest_id},
    )
    print(
        "[4/7] Coverage check: "
        f"in_manifest={coverage['total_in_manifest']} "
        f"PRESENT={coverage['present']} "
        f"MISSING={coverage['missing']} "
        f"CHANGED={coverage['metadata_differ']} "
        f"EXTRA={coverage['extra_in_backup']}"
    )

    # 5. Start recovery drill and poll until terminal status
    _, drill_start = _request(
        api_base_url,
        "POST",
        "drills",
        {
            "source_id": source_id,
            "scan_id": scan_id,
            "item_ids": item_ids,
            "manifest_id": manifest_id,
        },
    )
    drill_id = drill_start["drill_id"]

    def _check_drill():
        _, drill = _request(api_base_url, "GET", f"drills/{drill_id}")
        return drill["status"] in ("COMPLETE", "PARTIAL", "ERROR"), drill

    drill_out = _poll(_check_drill)
    print(
        f"[5/7] Recovery drill {drill_out['status']}: "
        f"PASS={drill_out['pass_count']} "
        f"FAIL={drill_out['fail_count']} "
        f"UNKNOWN={drill_out['unknown_count']} "
        f"ERROR={drill_out['error_count']} "
        f"(elapsed={drill_out.get('elapsed_seconds')}s)"
    )

    # 6. Print per-file formatted summary
    print("\n[6/7] Per-File Verification Summary")
    print("-" * 78)
    print(f"{'STATUS':<10} {'SIZE':>8}  {'RELATIVE PATH'}")
    print("-" * 78)
    for item in sorted(drill_out["drill_items"], key=lambda i: i["relative_path"]):
        size = item.get("size_bytes") or 0
        print(f"{item['status']:<10} {size:>8}  {item['relative_path']}")
    print("-" * 78)

    # 7. Export JSON report to data/reports/
    _, reps = _request(api_base_url, "GET", "reports?page=1&per_page=50")
    report = next((r for r in reps["reports"] if r["drill_id"] == drill_id), None)
    if not report:
        raise RuntimeError(f"Report not found for drill {drill_id}")

    _, report_json_text = _request(
        api_base_url, "GET", f"reports/{report['id']}/export?format=json", expect_json=False
    )
    reports_out_dir = root / "data" / "reports"
    reports_out_dir.mkdir(parents=True, exist_ok=True)
    export_file = reports_out_dir / f"demo_report_{drill_id}.json"
    export_file.write_text(report_json_text, encoding="utf-8")
    print(f"[7/7] Exported JSON report: data/reports/{export_file.name}")

    if cleanup:
        _, clean_res = _request(
            api_base_url, "DELETE", f"drills/{drill_id}", {"confirm": True}
        )
        print(f"      Cleaned up {len(clean_res['deleted_paths'])} isolated test artifact(s).")

    return {
        "source_id": source_id,
        "scan_id": scan_id,
        "manifest_id": manifest_id,
        "drill_id": drill_id,
        "report_id": report["id"],
        "report_path": f"data/reports/{export_file.name}",
        "coverage": coverage,
        "drill": drill_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the deterministic RECOVERX demo workflow.")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("RECOVERX_API_URL", "http://127.0.0.1:8000/api/v1"),
        help="RECOVERX API v1 base URL.",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Delete RECOVERX-created test run artifacts after exporting the report.",
    )
    args = parser.parse_args(argv)

    try:
        run_demo(args.api_url, cleanup=args.cleanup)
    except (DemoPathSafetyError, RuntimeError, TimeoutError, urllib.error.URLError) as exc:
        print(f"Demo execution failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
