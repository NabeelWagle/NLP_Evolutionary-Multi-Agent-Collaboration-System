"""Sandbox file operations on plain-text files (.md / .txt / code). CRUD + append + search."""
from __future__ import annotations

import re
from pathlib import Path
from ..sandbox.manager import SandboxViolation
from ..sandbox.formats import unsupported_document_extension

from ..core.schemas import ToolResult
from .gateway import Tool, ToolContext

_PATH = {"type": "string", "description": "Path relative to your workspace, e.g. 'notes/plan.md'."}


def _check_ext(path: str) -> str | None:
    if ext := unsupported_document_extension(path):
        return f"'{ext}' files are not supported. Use Markdown (.md) or plain text (.txt) for documents."
    return None


def _max_bytes(ctx: ToolContext) -> int:
    return int(getattr(ctx.settings.sandbox, "max_file_kb", 512)) * 1024


def _files(ctx: ToolContext, root: Path):
    """Walk without following links; validate each file before opening it."""
    ws = ctx.sandbox.workspace(ctx.agent_id).resolve()
    candidates = [root] if root.is_file() else root.rglob("*")
    for path in candidates:
        rel = path.relative_to(ws)
        if any(part in {".git", "_scratch"} for part in rel.parts):
            continue
        try:
            checked = ctx.sandbox.resolve(ctx.agent_id, str(rel))
        except SandboxViolation:
            continue
        if checked.is_file():
            yield checked


class ReadFile(Tool):
    name = "read_file"
    description = "Read a text file from your workspace."
    parameters = {"type": "object", "properties": {"path": _PATH}, "required": ["path"]}

    def run(self, ctx: ToolContext, path: str) -> ToolResult:
        if err := _check_ext(path):
            return ToolResult(ok=False, error=err)
        p = ctx.sandbox.resolve(ctx.agent_id, path)
        if not p.is_file():
            return ToolResult(ok=False, error=f"File not found: {path}")
        if p.stat().st_size > _max_bytes(ctx):
            return ToolResult(ok=False, error=f"File too large ({p.stat().st_size // 1024} KB).")
        return ToolResult(ok=True, output=p.read_text(encoding="utf-8", errors="replace"))


class WriteFile(Tool):
    name = "write_file"
    description = "Create or overwrite a text file in your workspace (use .md/.txt for documents)."
    parameters = {
        "type": "object",
        "properties": {"path": _PATH, "content": {"type": "string"}},
        "required": ["path", "content"],
    }

    def run(self, ctx: ToolContext, path: str, content: str) -> ToolResult:
        if err := _check_ext(path):
            return ToolResult(ok=False, error=err)
        if len(content.encode()) > _max_bytes(ctx):
            return ToolResult(ok=False, error="Content too large.")
        p = ctx.sandbox.resolve(ctx.agent_id, path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return ToolResult(ok=True, output=f"Wrote {len(content)} chars to {path}", artifacts=[str(p)])


class AppendFile(Tool):
    name = "append_file"
    description = "Append text to the end of a file (creates it if missing)."
    parameters = {
        "type": "object",
        "properties": {"path": _PATH, "content": {"type": "string"}},
        "required": ["path", "content"],
    }

    def run(self, ctx: ToolContext, path: str, content: str) -> ToolResult:
        if err := _check_ext(path):
            return ToolResult(ok=False, error=err)
        p = ctx.sandbox.resolve(ctx.agent_id, path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if (p.stat().st_size if p.exists() else 0) + len(content.encode("utf-8")) > _max_bytes(ctx):
            return ToolResult(ok=False, error="File would become too large.")
        with p.open("a", encoding="utf-8") as f:
            f.write(content)
        return ToolResult(ok=True, output=f"Appended {len(content)} chars to {path}", artifacts=[str(p)])


class UpdateFile(Tool):
    name = "update_file"
    description = "Replace an exact snippet of text in an existing file with new text."
    parameters = {
        "type": "object",
        "properties": {"path": _PATH, "old": {"type": "string"}, "new": {"type": "string"}},
        "required": ["path", "old", "new"],
    }

    def run(self, ctx: ToolContext, path: str, old: str, new: str) -> ToolResult:
        if err := _check_ext(path):
            return ToolResult(ok=False, error=err)
        if not old:
            return ToolResult(ok=False, error="The 'old' snippet must not be empty.")
        p = ctx.sandbox.resolve(ctx.agent_id, path)
        if not p.is_file():
            return ToolResult(ok=False, error=f"File not found: {path}")
        if p.stat().st_size > _max_bytes(ctx):
            return ToolResult(ok=False, error="File too large.")
        text = p.read_text(encoding="utf-8")
        count = text.count(old)
        if count == 0:
            return ToolResult(ok=False, error="The 'old' snippet was not found in the file. Read the file first.")
        updated = text.replace(old, new, 1)
        if len(updated.encode("utf-8")) > _max_bytes(ctx):
            return ToolResult(ok=False, error="Updated file would become too large.")
        p.write_text(updated, encoding="utf-8")
        note = f" (note: snippet occurs {count} times; replaced the first)" if count > 1 else ""
        return ToolResult(ok=True, output=f"Updated {path}{note}", artifacts=[str(p)])


class DeleteFile(Tool):
    name = "delete_file"
    description = "Delete a file from your workspace. Requires human approval."
    parameters = {"type": "object", "properties": {"path": _PATH}, "required": ["path"]}
    critical = True

    def describe_call(self, args):
        return f"DELETE file '{args.get('path')}'"

    def run(self, ctx: ToolContext, path: str) -> ToolResult:
        p = ctx.sandbox.resolve(ctx.agent_id, path)
        if not p.is_file():
            return ToolResult(ok=False, error=f"File not found: {path}")
        p.unlink()
        return ToolResult(ok=True, output=f"Deleted {path}")


class ListFiles(Tool):
    name = "list_files"
    description = "List files in your workspace (recursively) with sizes."
    parameters = {"type": "object", "properties": {"path": {**_PATH, "default": "."}}}

    def run(self, ctx: ToolContext, path: str = ".") -> ToolResult:
        root = ctx.sandbox.resolve(ctx.agent_id, path)
        if not root.exists():
            return ToolResult(ok=False, error=f"No such folder: {path}")
        ws = ctx.workspace.resolve()
        rows = []
        for p in _files(ctx, root):
            if _check_ext(str(p)):
                continue
            rows.append(f"{p.relative_to(ws)}  ({p.stat().st_size} B)")
            if len(rows) >= 300:
                break
        return ToolResult(ok=True, output="\n".join(rows[:300]) or "(empty)")


class SearchFiles(Tool):
    name = "search_files"
    description = "Search text (regex) in the files of your workspace. Returns file:line: match."
    parameters = {
        "type": "object",
        "properties": {"pattern": {"type": "string"}, "path": {**_PATH, "default": "."}},
        "required": ["pattern"],
    }

    def run(self, ctx: ToolContext, pattern: str, path: str = ".") -> ToolResult:
        try:
            rx = re.compile(pattern, re.I)
        except re.error as e:
            return ToolResult(ok=False, error=f"Bad regex: {e}")
        root = ctx.sandbox.resolve(ctx.agent_id, path)
        if not root.exists():
            return ToolResult(ok=False, error=f"No such path: {path}")
        ws = ctx.workspace.resolve()
        hits = []
        for f in _files(ctx, root):
            if _check_ext(str(f)) or f.stat().st_size > _max_bytes(ctx):
                continue
            try:
                for i, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{f.relative_to(ws)}:{i}: {line.strip()[:200]}")
                        if len(hits) >= 100:
                            break
            except OSError:
                continue
            if len(hits) >= 100:
                break
        return ToolResult(ok=True, output="\n".join(hits) or "(no matches)")


class CopyFiles(Tool):
    name = "copy_files"
    description = ("Copy a file or a whole folder to another place in your workspace, keeping the folder layout. "
                   "Use it to take a project a teammate shared (under inbox/<agent>/) into your own folders, "
                   "e.g. before git_commit, which ignores inbox/. Existing files at the destination are replaced.")
    parameters = {
        "type": "object",
        "properties": {
            "source": {**_PATH, "description": "File or folder to copy, e.g. 'inbox/dev/booking'."},
            "destination": {**_PATH, "description": "Target file or folder, e.g. 'booking' or '.'."},
        },
        "required": ["source", "destination"],
    }
    max_files = 500

    def run(self, ctx: ToolContext, source: str, destination: str) -> ToolResult:
        import shutil

        src = ctx.sandbox.resolve(ctx.agent_id, source)
        dst = ctx.sandbox.resolve(ctx.agent_id, destination)
        if not src.exists():
            return ToolResult(ok=False, error=f"Not found: {source}")
        if src == dst:
            return ToolResult(ok=False, error="Source and destination are the same.")
        if src.is_dir() and src in dst.parents:
            return ToolResult(ok=False, error="The destination must not be inside the source folder.")
        ws = ctx.workspace.resolve()
        files = list(_files(ctx, src))
        if not files:
            return ToolResult(ok=False, error=f"No files to copy in {source}.")
        if len(files) > self.max_files:
            return ToolResult(ok=False, error=f"Too many files ({len(files)}); copy a smaller folder.")
        pairs = []
        for f in files:
            if err := _check_ext(str(f)):
                return ToolResult(ok=False, error=f"Cannot copy unsupported document format: {err}")
            target = dst if src.is_file() else dst / f.relative_to(src)
            target = ctx.sandbox.resolve(ctx.agent_id, str(target.relative_to(ws)))  # re-check every target
            if err := _check_ext(str(target)):
                return ToolResult(ok=False, error=f"Cannot copy to unsupported document format: {err}")
            if target.exists() and not target.is_file():
                return ToolResult(ok=False, error=f"A folder is in the way: {target.relative_to(ws).as_posix()}")
            if target.is_file() and target.read_bytes().strip() and not f.read_bytes().strip():
                # same rule as the gateway's empty-file guard: emptying a file needs human approval
                return ToolResult(ok=False, error=f"Copying would empty {target.relative_to(ws).as_posix()}; "
                                                  "use write_file so the human can approve it.")
            pairs.append((f, target))
        for f, target in pairs:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, target)
        copied = [t.relative_to(ws).as_posix() for _, t in pairs]
        listing = "\n".join(copied[:50]) + (f"\n... and {len(copied) - 50} more" if len(copied) > 50 else "")
        return ToolResult(ok=True, output=f"Copied {len(copied)} file(s):\n{listing}",
                          artifacts=[str(t) for _, t in pairs])
