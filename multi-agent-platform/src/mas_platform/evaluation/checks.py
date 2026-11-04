"""File and text checks the harness uses after a task run."""

from __future__ import annotations

from pathlib import Path

from mas_platform.core.schemas import TaskSpec
from mas_platform.sandbox.manager import Sandbox


def check_task(task: TaskSpec, sandboxes: dict[str, Sandbox]) -> tuple[bool, str]:
    notes: list[str] = []
    ok = True
    seen: set[str] = set()
    for relative in task.expect_files:
        seen.add(relative)
        found = _find(sandboxes, relative)
        if found is None:
            ok = False
            notes.append(f"missing file: {relative}")
            continue
        needle = task.expect_substrings.get(relative)
        if needle is not None and not _contains(found, needle):
            ok = False
            notes.append(f"file {relative} does not contain the expected text")
    for relative, needle in task.expect_substrings.items():
        if relative in seen:
            continue
        found = _find(sandboxes, relative)
        if found is None or not _contains(found, needle):
            ok = False
            notes.append(f"file {relative} does not contain the expected text")
    return ok, "\n".join(notes)


def _find(sandboxes: dict[str, Sandbox], relative: str) -> Path | None:
    for sandbox in sandboxes.values():
        try:
            path = sandbox.resolve(relative)
        except (ValueError, PermissionError):
            continue
        if path.is_file():
            return path
    return None


def _contains(path: Path, needle: str) -> bool:
    try:
        return needle in path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False
