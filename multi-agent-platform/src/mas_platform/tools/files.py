"""Sandbox file operations: read, write, update, and delete text or Markdown files."""

from __future__ import annotations

from mas_platform.core.schemas import clip
from mas_platform.sandbox.manager import Sandbox, allowed_suffix, safe_relative


def list_files(sandbox: Sandbox, arguments: dict) -> str:
    del arguments
    names = sorted(sandbox.files())
    if not names:
        return "(empty)"
    shown = names[:200]
    suffix = "" if len(names) <= 200 else f"\n...[{len(names) - 200} more]"
    return "\n".join(shown) + suffix


def read_file(sandbox: Sandbox, arguments: dict) -> str:
    try:
        path = sandbox.resolve(str(arguments.get("path", "")))
    except (ValueError, PermissionError) as exc:
        return f"error: {exc}"
    if not path.is_file():
        return "error: file not found"
    if not allowed_suffix(path):
        return "error: only .md, .txt, and .py files can be read"
    try:
        return clip(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return "error: file is not valid text"


def write_file(sandbox: Sandbox, arguments: dict) -> str:
    try:
        relative = safe_relative(arguments.get("path", ""))
        path = sandbox.resolve(relative)
    except (ValueError, PermissionError) as exc:
        return f"error: {exc}"
    if not allowed_suffix(path):
        return "error: only .md, .txt, and .py files can be written"
    content = arguments.get("content")
    if not isinstance(content, str):
        return "error: content must be a string"
    if len(content) > 200_000:
        return "error: content too large"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        return f"error: {exc}"
    return f"wrote {relative}"


def delete_file(sandbox: Sandbox, arguments: dict) -> str:
    try:
        relative = safe_relative(arguments.get("path", ""))
        path = sandbox.resolve(relative)
    except (ValueError, PermissionError) as exc:
        return f"error: {exc}"
    if not path.exists():
        return "error: file not found"
    if path.is_dir():
        return "error: refusing to delete a directory"
    try:
        path.unlink()
    except OSError as exc:
        return f"error: {exc}"
    return f"deleted {relative}"
