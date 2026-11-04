"""Collects files an agent created and writes the per-task manifest."""

from __future__ import annotations

from pathlib import Path

from mas_platform.core.schemas import RunRecord
from mas_platform.sandbox.manager import Sandbox, allowed_suffix


def changed_files(before: dict[str, int], after: dict[str, int]) -> list[str]:
    changed = [name for name, stamp in after.items() if before.get(name) != stamp]
    return sorted(changed)


def export_files(sandbox: Sandbox, relative_paths: list[str], dest: Path) -> None:
    """Copy text deliverables out of the sandbox so a run has one output folder."""

    for relative in relative_paths:
        try:
            source = sandbox.resolve(relative)
        except (ValueError, PermissionError):
            continue
        if not source.is_file() or not allowed_suffix(source):
            continue
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        except UnicodeDecodeError:
            continue


def write_manifest(directory: Path, record: RunRecord) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "manifest.json"
    path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    return path
