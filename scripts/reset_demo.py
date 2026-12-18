"""
RECOVERX — Deterministic Demo Reset Script.

Safely resets the synthetic demo dataset under `<project_root>/data/demo/` and
regenerates `<project_root>/data/manifests/demo_manifest.json`.

Security & safety guarantees:
- NEVER accepts an arbitrary path for deletion.
- Resolves the target directory via Path.resolve() and verifies it ends with
  the exact suffix `<os.sep>data<os.sep>demo` before deleting anything.
- Aborts with exit code 1 if path verification fails.
- Uses synthetic deterministic content and fixed timestamps only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

DEMO_SOURCE_NAME = "RECOVERX Synthetic Demo"
FIXED_MTIME_ISO = "2026-12-01T12:00:00+00:00"
FIXED_MTIME_EPOCH = datetime.fromisoformat(FIXED_MTIME_ISO).timestamp()
ALTERED_MTIME_ISO = "2026-12-10T15:30:00+00:00"
ALTERED_MTIME_EPOCH = datetime.fromisoformat(ALTERED_MTIME_ISO).timestamp()

EXPECTED_RESULTS_MD = "\n".join([
    "# RECOVERX Demo — Expected Results",
    "",
    "This dataset under `data/demo/` is deterministic and contains synthetic files only.",
    "",
    "## Demo Files & Expected Outcomes",
    "",
    "| Relative Path | On Disk | In Manifest | Coverage | Drill | Reason |",
    "|---|---|---|---|---|---|",
    "| `EXPECTED_RESULTS.md` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Matches SHA-256. |",
    "| `config/app_settings.json` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Matches SHA-256. |",
    "| `My Documents/annual report 2024.txt` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | "
    "Spaces in path; matches SHA-256. |",
    "| `archives/2026/q4/ledger_snapshot.csv` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | "
    "Nested 3+ dirs; matches SHA-256. |",
    "| `logs/system_events.log` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | "
    "Larger log; matches SHA-256. |",
    "| `critical/deleted_recovery_key.txt` | **No** | Yes (SHA-256) | `MISSING` | *N/A* | "
    "Absent from backup directory. |",
    "| `records/customer_export.csv` | Yes | Yes (old SHA) | `METADATA_DIFFER` | `FAIL` | "
    "Bytes, size, and mtime altered. |",
    "| `notes/untracked_notes.txt` | Yes | Yes (`null`) | `PRESENT` | `UNKNOWN` | "
    "No trusted SHA-256 hash. |",
    "| `temp/extra_unlisted_artifact.txt` | Yes | **No** | `EXTRA` | `UNKNOWN` | "
    "Not listed in manifest. |",
    "",
    "## Aggregate Expected Counts",
    "",
    "- **Files discovered on disk (Inventory Scan)**: `8`",
    "- **Coverage Check** (`POST /api/v1/coverage/check`):",
    "  - `total_in_manifest`: `8`",
    "  - `present`: `6`",
    "  - `missing`: `1`",
    "  - `metadata_differ`: `1`",
    "  - `extra_in_backup`: `1`",
    "- **Recovery Drill** (`POST /api/v1/drills` on all `8` files with `demo_manifest.json`):",
    "  - `status`: `COMPLETE`",
    "  - `total_files`: `8`",
    "  - `pass_count`: `5`",
    "  - `fail_count`: `1`",
    "  - `unknown_count`: `2`",
    "  - `error_count`: `0`",
    "  - `not_tested_count`: `0`",
    "",
])


class DemoPathSafetyError(ValueError):
    """Raised when a demo path fails canonical boundary validation."""


def get_project_root() -> Path:
    """Return the canonical `<repo>/recoverx` project root directory."""
    return Path(__file__).resolve().parent.parent


def assert_is_demo_dir(target: Path) -> Path:
    """
    Verify using Path.resolve() that *target* ends with the exact suffix
    `<os.sep>data<os.sep>demo`. Never trusts raw strings.
    """
    resolved = target.resolve()
    expected_suffix = f"{os.sep}data{os.sep}demo"
    if (
        len(resolved.parts) < 3
        or resolved.parts[-2:] != ("data", "demo")
        or not str(resolved).endswith(expected_suffix)
    ):
        raise DemoPathSafetyError(
            "Aborting: target directory does not appear to be the RECOVERX demo directory."
        )
    return resolved


def assert_is_demo_manifest_path(target: Path) -> Path:
    """Verify *target* is strictly `<...>/data/manifests/demo_manifest.json`."""
    resolved = target.resolve()
    if (
        len(resolved.parts) < 4
        or resolved.parent.parts[-2:] != ("data", "manifests")
        or resolved.name != "demo_manifest.json"
    ):
        raise DemoPathSafetyError(
            "Aborting: target manifest path is outside the RECOVERX demo manifests directory."
        )
    return resolved


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_demo_spec() -> dict:
    """Return deterministic synthetic file contents and manifest expectations."""
    large_csv_rows = ["id,account,quarter,amount_cents"] + [
        f"{i},ACCT-{1000 + i},2026Q4,{12500 + i * 37}" for i in range(1, 151)
    ]
    large_log_lines = [
        f"2026-12-01T12:{i:02d}:00Z INFO recoverx-demo synthetic event seq={i}"
        for i in range(1, 41)
    ]

    normal_files: dict[str, bytes] = {
        "EXPECTED_RESULTS.md": EXPECTED_RESULTS_MD.encode("utf-8"),
        "config/app_settings.json": (
            b'{\n  "environment": "demo",\n  "retention_days": 30,\n  "compression": "none"\n}\n'
        ),
        "My Documents/annual report 2024.txt": (
            b"RECOVERX Synthetic Annual Report (Demo Only)\n"
            b"Summary: All figures in this document are fictional synthetic placeholders.\n"
        ),
        "archives/2026/q4/ledger_snapshot.csv": ("\n".join(large_csv_rows) + "\n").encode("utf-8"),
        "logs/system_events.log": ("\n".join(large_log_lines) + "\n").encode("utf-8"),
    }

    missing_rel = "critical/deleted_recovery_key.txt"
    missing_bytes = b"SYNTHETIC_MISSING_KEY_MATERIAL_NOT_REAL\n"

    altered_rel = "records/customer_export.csv"
    altered_trusted_bytes = b"id,name,region\n1,Synthetic Alpha,North\n2,Synthetic Beta,South\n"
    altered_disk_bytes = (
        b"id,name,region\n1,Synthetic Alpha,CORRUPTED_BYTES\n"
        b"2,Synthetic Beta,TAMPERED_RECORD_EXTRA_PAYLOAD\n"
    )

    unknown_rel = "notes/untracked_notes.txt"
    unknown_bytes = b"Synthetic file with intentionally omitted trusted digest.\n"

    extra_rel = "temp/extra_unlisted_artifact.txt"
    extra_bytes = b"Synthetic extra artifact present on disk but absent from manifest.\n"

    return {
        "normal_files": normal_files,
        "missing": (missing_rel, missing_bytes),
        "altered": (altered_rel, altered_trusted_bytes, altered_disk_bytes),
        "unknown": (unknown_rel, unknown_bytes),
        "extra": (extra_rel, extra_bytes),
    }


def reset_demo_filesystem(project_root: Path | None = None) -> tuple[Path, Path]:
    """
    Safely delete and recreate `<project_root>/data/demo/` and
    `<project_root>/data/manifests/demo_manifest.json`.

    Returns:
        (resolved demo_dir, resolved manifest_path)
    """
    root = (project_root or get_project_root()).resolve()
    demo_dir = assert_is_demo_dir(root / "data" / "demo")
    manifest_path = assert_is_demo_manifest_path(
        root / "data" / "manifests" / "demo_manifest.json"
    )

    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    demo_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    spec = _build_demo_spec()
    entries: list[dict] = []

    def _write_disk_file(rel_path: str, payload: bytes, epoch: float) -> None:
        dest = (demo_dir / rel_path).resolve()
        # Extra defense-in-depth: confirm child remains inside demo_dir
        if not str(dest).startswith(str(demo_dir) + os.sep):
            raise DemoPathSafetyError(f"Refusing to write outside demo directory: {rel_path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        os.utime(dest, (epoch, epoch))

    # 1. Normal files (disk + manifest with trusted sha256)
    for rel, data in spec["normal_files"].items():
        _write_disk_file(rel, data, FIXED_MTIME_EPOCH)
        entries.append(
            {
                "relative_path": rel,
                "size_bytes": len(data),
                "modified_at": FIXED_MTIME_ISO,
                "sha256": _sha256_bytes(data),
            }
        )

    # 2. Missing file (manifest only; absent from disk)
    missing_rel, missing_bytes = spec["missing"]
    entries.append(
        {
            "relative_path": missing_rel,
            "size_bytes": len(missing_bytes),
            "modified_at": FIXED_MTIME_ISO,
            "sha256": _sha256_bytes(missing_bytes),
        }
    )

    # 3. Altered file (trusted digest in manifest; modified bytes + mtime on disk)
    altered_rel, altered_trusted, altered_disk = spec["altered"]
    _write_disk_file(altered_rel, altered_disk, ALTERED_MTIME_EPOCH)
    entries.append(
        {
            "relative_path": altered_rel,
            "size_bytes": len(altered_trusted),
            "modified_at": FIXED_MTIME_ISO,
            "sha256": _sha256_bytes(altered_trusted),
        }
    )

    # 4. Unknown-hash file (disk + manifest with sha256=None)
    unknown_rel, unknown_bytes = spec["unknown"]
    _write_disk_file(unknown_rel, unknown_bytes, FIXED_MTIME_EPOCH)
    entries.append(
        {
            "relative_path": unknown_rel,
            "size_bytes": len(unknown_bytes),
            "modified_at": FIXED_MTIME_ISO,
            "sha256": None,
        }
    )

    # 5. Extra unlisted file (disk only; omitted from manifest)
    extra_rel, extra_bytes = spec["extra"]
    _write_disk_file(extra_rel, extra_bytes, FIXED_MTIME_EPOCH)

    manifest_doc = {
        "schema_version": "1",
        "created_at": FIXED_MTIME_ISO,
        "description": "RECOVERX deterministic synthetic demo reference manifest",
        "entries": sorted(entries, key=lambda e: e["relative_path"]),
    }
    manifest_path.write_text(json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8")
    return demo_dir, manifest_path


def _api_request(base_url: str, method: str, path: str, body=None):
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    if not url.startswith(("http://", "https://")):
        raise ValueError("API URL must use http:// or https:// scheme.")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
        raw = resp.read()
        if resp.status == 204 or not raw:
            return resp.status, None
        return resp.status, json.loads(raw.decode("utf-8"))


def register_demo_source_via_api(api_base_url: str, demo_dir: Path) -> str | None:
    """
    If the RECOVERX backend is reachable, remove any existing demo source
    registration and re-register `data/demo/` as a local source.
    Returns the registered source_id, or None if the server is unreachable.
    """
    try:
        st, sources = _api_request(api_base_url, "GET", "sources")
        if st != 200 or not isinstance(sources, list):
            return None
        for src in sources:
            if src.get("name") == DEMO_SOURCE_NAME or src.get("root_path", "").endswith(
                "data/demo"
            ):
                _api_request(api_base_url, "DELETE", f"sources/{src['id']}")

        _, created = _api_request(
            api_base_url,
            "POST",
            "sources/local",
            {"name": DEMO_SOURCE_NAME, "root_path": str(demo_dir)},
        )
        return created["id"]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset the RECOVERX synthetic demo dataset (safe fixed path only)."
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("RECOVERX_API_URL", "http://127.0.0.1:8000/api/v1"),
        help="RECOVERX API v1 base URL (used to refresh source registration if server is running).",
    )
    parser.add_argument(
        "--no-api",
        action="store_true",
        help="Skip API source registration and reset filesystem artifacts only.",
    )
    args = parser.parse_args(argv)

    try:
        demo_dir, manifest_path = reset_demo_filesystem()
    except DemoPathSafetyError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(f"Reset demo directory: data/demo ({len(list(demo_dir.rglob('*')))} entries)")
    print(f"Generated reference manifest: data/manifests/{manifest_path.name}")

    if not args.no_api:
        source_id = register_demo_source_via_api(args.api_url, demo_dir)
        if source_id:
            print(f"Re-registered demo source in API: {source_id}")
        else:
            print("Note: Backend API not reachable; skipped live source registration.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
