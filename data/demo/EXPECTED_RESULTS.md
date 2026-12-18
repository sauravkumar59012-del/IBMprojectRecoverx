# RECOVERX Demo — Expected Results

This dataset under `data/demo/` is deterministic and contains synthetic files only.

## Demo Files & Expected Outcomes

| Relative Path | On Disk | In Manifest | Coverage | Drill | Reason |
|---|---|---|---|---|---|
| `EXPECTED_RESULTS.md` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Matches SHA-256. |
| `config/app_settings.json` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Matches SHA-256. |
| `My Documents/annual report 2024.txt` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Spaces in path; matches SHA-256. |
| `archives/2026/q4/ledger_snapshot.csv` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Nested 3+ dirs; matches SHA-256. |
| `logs/system_events.log` | Yes | Yes (SHA-256) | `PRESENT` | `PASS` | Larger log; matches SHA-256. |
| `critical/deleted_recovery_key.txt` | **No** | Yes (SHA-256) | `MISSING` | *N/A* | Absent from backup directory. |
| `records/customer_export.csv` | Yes | Yes (old SHA) | `METADATA_DIFFER` | `FAIL` | Bytes, size, and mtime altered. |
| `notes/untracked_notes.txt` | Yes | Yes (`null`) | `PRESENT` | `UNKNOWN` | No trusted SHA-256 hash. |
| `temp/extra_unlisted_artifact.txt` | Yes | **No** | `EXTRA` | `UNKNOWN` | Not listed in manifest. |

## Aggregate Expected Counts

- **Files discovered on disk (Inventory Scan)**: `8`
- **Coverage Check** (`POST /api/v1/coverage/check`):
  - `total_in_manifest`: `8`
  - `present`: `6`
  - `missing`: `1`
  - `metadata_differ`: `1`
  - `extra_in_backup`: `1`
- **Recovery Drill** (`POST /api/v1/drills` on all `8` files with `demo_manifest.json`):
  - `status`: `COMPLETE`
  - `total_files`: `8`
  - `pass_count`: `5`
  - `fail_count`: `1`
  - `unknown_count`: `2`
  - `error_count`: `0`
  - `not_tested_count`: `0`
