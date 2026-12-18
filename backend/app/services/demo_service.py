"""
RECOVERX — Demo service.

Reuses the canonical `scripts/reset_demo.py` module so dataset generation and
`data/demo` boundary checks have a single source of truth.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.task_registry import task_registry
from app.models.orm import BackupItem, DrillItem, Source
from app.schemas.manifest import ManifestEntry
from app.schemas.report import CoverageCheckResponse
from app.schemas.source import SourceCreate
from app.services import (
    audit_service,
    coverage_service,
    drill_service,
    inventory_service,
    manifest_service,
    source_service,
)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_reset_demo_module() -> ModuleType:
    script_path = _project_root() / "scripts" / "reset_demo.py"
    if not script_path.exists():
        raise HTTPException(
            status_code=500,
            detail="Demo reset script not found in project.",
        )
    spec = importlib.util.spec_from_file_location("recoverx_reset_demo", script_path)
    if spec is None or spec.loader is None:
        raise HTTPException(status_code=500, detail="Could not load demo reset module.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["recoverx_reset_demo"] = module
    spec.loader.exec_module(module)
    return module


def reset_demo_environment(db: Session) -> dict:
    """Reset `data/demo/`, regenerate manifest, and register demo source + manifest."""
    mod = _load_reset_demo_module()
    root = _project_root()
    demo_dir, manifest_path = mod.reset_demo_filesystem(root)

    # Remove previous demo source registrations (never deletes files on disk)
    existing_sources = db.query(Source).all()
    for src in existing_sources:
        if (
            src.name == mod.DEMO_SOURCE_NAME
            or Path(src.root_path).resolve() == demo_dir.resolve()
        ):
            source_service.remove_source(db, src.id)

    source = source_service.register_local_source(
        db,
        SourceCreate(name=mod.DEMO_SOURCE_NAME, root_path=str(demo_dir)),
    )

    manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = [ManifestEntry(**e) for e in manifest_raw["entries"]]
    manifest = manifest_service.import_manifest(
        db,
        source=source,
        name="Demo Reference Manifest",
        entries_input=entries,
    )

    audit_service.record_event(
        db,
        audit_service.AuditEventType.DEMO_RESET,
        f"Demo environment reset with {len(entries)} manifest entries.",
        source_id=source.id,
    )

    return {
        "source_id": source.id,
        "manifest_id": manifest.id,
        "demo_dir": "data/demo",
        "manifest_path": "data/manifests/demo_manifest.json",
        "entry_count": len(entries),
    }


def prepare_demo_run(
    db: Session,
) -> tuple[Source, str, str, str, CoverageCheckResponse, str]:
    """
    Reset demo data, run inventory scan + coverage check, and create a PENDING
    drill record ready for background execution.
    """
    reset_info = reset_demo_environment(db)
    source_id = reset_info["source_id"]
    manifest_id = reset_info["manifest_id"]

    source = source_service.get_source_or_404(db, source_id)
    scan = inventory_service.create_scan_record(db, source_id)
    inventory_service.run_scan(db, source, scan.id)

    db.refresh(scan)
    if scan.status != "COMPLETE":
        raise HTTPException(
            status_code=500,
            detail="Demo inventory scan failed to complete.",
        )

    coverage = coverage_service.check_coverage(db, source_id, manifest_id)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.COVERAGE_CHECKED,
        (
            f"Demo coverage check: {coverage.present} present, "
            f"{coverage.missing} missing, {coverage.metadata_differ} changed."
        ),
        source_id=source_id,
    )

    items = db.query(BackupItem).filter(BackupItem.scan_id == scan.id).all()
    item_ids = [i.id for i in items]
    drill = drill_service.create_drill_record(
        db,
        source_id=source_id,
        scan_id=scan.id,
        item_ids=item_ids,
        manifest_id=manifest_id,
    )
    for item in items:
        db.add(
            DrillItem(
                id=str(uuid.uuid4()),
                drill_id=drill.id,
                backup_item_id=item.id,
                relative_path=item.relative_path,
                status="NOT_TESTED",
            )
        )
    db.commit()

    task_id = str(uuid.uuid4())
    task_registry.register(task_id, drill.id, "drill")
    return source, scan.id, manifest_id, drill.id, coverage, task_id
