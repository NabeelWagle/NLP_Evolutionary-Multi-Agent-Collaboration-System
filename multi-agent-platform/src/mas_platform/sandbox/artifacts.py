"""Content-based workspace changes, excluding execution internals and symbolic links."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

Snapshot = dict[str, tuple[int, str]]
EXCLUDED = {".git", ".venv", "__pycache__", ".pytest_cache", "_scratch"}


def snapshot(workspace: Path) -> Snapshot:
    result: Snapshot = {}
    for parent, dirs, files in os.walk(workspace, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and not (Path(parent) / d).is_symlink())
        for name in sorted(files):
            file = Path(parent) / name
            if name in EXCLUDED or file.is_symlink() or not file.is_file():
                continue
            try:
                digest = hashlib.sha256()
                size = 0
                with file.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(65536), b""):
                        size += len(chunk)
                        digest.update(chunk)
                result[file.relative_to(workspace).as_posix()] = (size, digest.hexdigest())
            except OSError:
                continue  # files may disappear during execution
    return result


def diff(before: Snapshot, after: Snapshot) -> dict[str, list[str]]:
    return {
        "created": sorted(after.keys() - before.keys()),
        "modified": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
        "deleted": sorted(before.keys() - after.keys()),
    }
