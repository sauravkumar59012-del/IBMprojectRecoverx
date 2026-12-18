"""
RECOVERX — Report service.

Generates JSON and CSV exports of drill results.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.orm import Drill, DrillItem, Report
from app.services.audit_service import AuditEventType, record_event


def get_report_or_404(db: Session, report_id: str) -> Report:
    from fastapi import HTTPException
    report = db.query(Report).filter(Report.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail=f"Report '{report_id}' not found.")
    return report


def list_reports(
    db: Session,
    page: int = 1,
    per_page: int = 50,
) -> tuple[int, list[Report]]:
    per_page = min(per_page, 200)
    offset = (page - 1) * per_page
    total = db.query(Report).count()
    reports = (
        db.query(Report)
        .order_by(Report.created_at.desc())
        .offset(offset)
        .limit(per_page)
        .all()
    )
    return total, reports


def _build_report_dict(drill: Drill, drill_items: list[DrillItem]) -> dict:
    """Build the canonical report dictionary from a drill and its items."""
    return {
        "report_id": None,  # Filled by caller
        "generated_at": datetime.now(UTC).isoformat(),
        "drill": {
            "id": drill.id,
            "source_id": drill.source_id,
            "scan_id": drill.scan_id,
            "manifest_id": drill.manifest_id,
            "status": drill.status,
            "started_at": drill.started_at,
            "finished_at": drill.finished_at,
            "total_files": drill.total_files,
            "pass_count": drill.pass_count,
            "fail_count": drill.fail_count,
            "unknown_count": drill.unknown_count,
            "error_count": drill.error_count,
            "not_tested_count": drill.not_tested_count,
            "unsupported_count": getattr(drill, "unsupported_count", 0) or 0,
            "bytes_restored": drill.bytes_restored,
        },
        "limitations": [
            "SHA-256 comparison proves byte-for-byte equality to the trusted reference only. "
            "It does not prove the reference was correct, the file is malware-free, "
            "or the backup provider is trustworthy.",
            "UNKNOWN status means no trusted reference hash was available for comparison.",
            "Timestamps alone do not prove a successful backup.",
        ],
        "items": [
            {
                "relative_path": item.relative_path,
                "status": item.status,
                "source_hash": item.source_hash,
                "restored_hash": item.restored_hash,
                "size_bytes": item.size_bytes,
                "error_detail": item.error_detail,
            }
            for item in drill_items
        ],
    }


def export_report_json(db: Session, report_id: str) -> str:
    """Generate and return the JSON export content as a string."""
    report = get_report_or_404(db, report_id)
    drill = db.query(Drill).filter(Drill.id == report.drill_id).first()
    if not drill:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Associated drill not found.")

    drill_items = db.query(DrillItem).filter(DrillItem.drill_id == drill.id).all()
    data = _build_report_dict(drill, drill_items)
    data["report_id"] = report_id

    settings = get_settings()
    settings.ensure_dirs()
    file_path = settings.reports_dir / f"report-{report_id}.json"
    json_str = json.dumps(data, indent=2, default=str)
    file_path.write_text(json_str, encoding="utf-8")

    report.json_path = str(file_path)
    db.commit()

    record_event(
        db,
        AuditEventType.REPORT_EXPORTED,
        f"Report '{report_id}' exported as JSON.",
        drill_id=drill.id,
    )

    return json_str


def export_report_csv(db: Session, report_id: str) -> str:
    """Generate and return the CSV export content as a string."""
    report = get_report_or_404(db, report_id)
    drill = db.query(Drill).filter(Drill.id == report.drill_id).first()
    if not drill:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Associated drill not found.")

    drill_items = db.query(DrillItem).filter(DrillItem.drill_id == drill.id).all()

    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "report_id", "drill_id", "relative_path", "status",
            "source_hash", "restored_hash", "size_bytes", "error_detail",
        ],
        lineterminator="\r\n",
    )
    writer.writeheader()
    for item in drill_items:
        writer.writerow({
            "report_id": report_id,
            "drill_id": drill.id,
            "relative_path": item.relative_path,
            "status": item.status,
            "source_hash": item.source_hash or "",
            "restored_hash": item.restored_hash or "",
            "size_bytes": item.size_bytes or "",
            "error_detail": item.error_detail or "",
        })

    csv_str = output.getvalue()

    settings = get_settings()
    settings.ensure_dirs()
    file_path = settings.reports_dir / f"report-{report_id}.csv"
    file_path.write_text(csv_str, encoding="utf-8")

    report.csv_path = str(file_path)
    db.commit()

    record_event(
        db,
        AuditEventType.REPORT_EXPORTED,
        f"Report '{report_id}' exported as CSV.",
        drill_id=drill.id,
    )

    return csv_str
