"""
RECOVERX — In-process task registry.

FastAPI BackgroundTasks run in the same process as the HTTP server.
This registry provides a lightweight, thread-safe way to track task state
(PENDING → RUNNING → COMPLETE/ERROR) keyed by UUID, so clients can poll
task status via GET /api/v1/drills/{drill_id}.

IMPORTANT LIMITATION: This registry does NOT survive process restarts.
On startup, all in-flight drills in the database whose status is RUNNING
will be reset to ERROR with the reason 'interrupted-by-restart'.  This is
done in app startup code.

For production multi-worker deployments, replace this module with a Celery
task queue backed by Redis or similar persistent broker.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Optional


class TaskState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"
    ERROR = "ERROR"


@dataclass
class TaskRecord:
    task_id: str
    entity_id: str           # drill_id or scan_id
    entity_type: str         # "drill" or "scan"
    state: TaskState = TaskState.PENDING
    error: Optional[str] = None
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: Optional[str] = None


class TaskRegistry:
    """Thread-safe in-memory registry of background tasks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskRecord] = {}

    def register(self, task_id: str, entity_id: str, entity_type: str) -> TaskRecord:
        record = TaskRecord(task_id=task_id, entity_id=entity_id, entity_type=entity_type)
        with self._lock:
            self._tasks[task_id] = record
        return record

    def set_running(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].state = TaskState.RUNNING

    def set_complete(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].state = TaskState.COMPLETE
                self._tasks[task_id].finished_at = datetime.now(UTC).isoformat()

    def set_error(self, task_id: str, error: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].state = TaskState.ERROR
                self._tasks[task_id].error = error
                self._tasks[task_id].finished_at = datetime.now(UTC).isoformat()

    def get(self, task_id: str) -> Optional[TaskRecord]:
        with self._lock:
            return self._tasks.get(task_id)

    def all_tasks(self) -> list[TaskRecord]:
        with self._lock:
            return list(self._tasks.values())


# Module-level singleton — shared across all requests in this process.
task_registry = TaskRegistry()
