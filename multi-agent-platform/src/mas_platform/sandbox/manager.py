"""Creates, isolates, and tears down private agent sandboxes and filesystems."""

from __future__ import annotations

import re
from pathlib import Path

_AGENT_ID = re.compile(r"[A-Za-z0-9_-]+")
_ALLOWED_SUFFIXES = {".md", ".txt", ".py"}


def safe_relative(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("path is required")
    text = value.replace("\\", "/").strip()
    if text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise ValueError("absolute paths are not allowed")
    if "\x00" in text:
        raise ValueError("invalid path")
    return text


class Sandbox:
    """One agent's private workspace. Every path is checked against this root."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative: str) -> Path:
        relative = safe_relative(relative)
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise PermissionError("path escapes the sandbox")
        if candidate == self.root:
            raise ValueError("path must be a file inside the sandbox")
        return candidate

    def files(self) -> set[str]:
        if not self.root.exists():
            return set()
        found: set[str] = set()
        for path in self.root.rglob("*"):
            if path.is_file():
                found.add(path.relative_to(self.root).as_posix())
        return found

    def fingerprint(self) -> dict[str, int]:
        stamps: dict[str, int] = {}
        for name in self.files():
            stamps[name] = self.resolve(name).stat().st_mtime_ns
        return stamps


class SandboxManager:
    def __init__(self, runtime_dir: Path) -> None:
        self.base = runtime_dir / "sandboxes"

    def for_agent(self, agent_id: str) -> Sandbox:
        if not _AGENT_ID.fullmatch(agent_id):
            raise ValueError(f"invalid agent id: {agent_id}")
        return Sandbox(self.base / agent_id / "workspace")


def allowed_suffix(path: Path) -> bool:
    return path.suffix.lower() in _ALLOWED_SUFFIXES
