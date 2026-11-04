"""Persists one JSON file per task run."""

from __future__ import annotations

import re
from pathlib import Path

from mas_platform.core.schemas import RunRecord


class TaskStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def save(self, record: RunRecord) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{safe_task_id(record.task_id)}.json"
        path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return path


def safe_task_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "-", raw).strip("-")
    return cleaned[:80] or "task"
