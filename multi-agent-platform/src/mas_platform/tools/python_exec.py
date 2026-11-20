"""Python and pytest execution through the common sandbox boundary."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from ..core.schemas import ToolResult
from ..sandbox.artifacts import EXCLUDED
from ..sandbox.formats import on_request_extension
from .gateway import Tool, ToolContext

BACKUP_LIMIT_BYTES = 50 * 1024 * 1024   # bigger workspaces are not backed up (deletes are still reported)


def _backup(workspace: Path, dest: Path) -> bool:
    """Copy the workspace's files to `dest` so deletes made by code can be undone. False if too big."""
    files, total = [], 0
    for parent, dirs, names in os.walk(workspace, followlinks=False):
        dirs[:] = [d for d in dirs if d not in EXCLUDED and not (Path(parent) / d).is_symlink()]
        for name in names:
            f = Path(parent) / name
            if f.is_symlink() or not f.is_file():
                continue
            total += f.stat().st_size
            if total > BACKUP_LIMIT_BYTES:
                return False
            files.append(f)
    for f in files:
        target = dest / f.relative_to(workspace)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
    return True


def _unasked_formats(ctx: ToolContext, ws: Path, created: list[str]) -> str | None:
    """Code created HTML the human didn't ask for: ask now; if declined, remove those files."""
    allowed = getattr(ctx.sandbox, "allowed_formats", None)
    if allowed is None:
        return None
    new = [rel for rel in created if (ext := on_request_extension(rel)) and ext not in allowed]
    if not new:
        return None
    if ctx.human is not None and ctx.human.approve(
            ctx.agent_id, f"Code created HTML file(s) {', '.join(sorted(new))} (not Markdown/text). "
                          "Allow HTML for this task?"):
        ctx.sandbox.allow_format(".html")
        return None
    for rel in new:
        (ws / rel).unlink(missing_ok=True)
    return ("The human did not ask for HTML and declined it, so these files were removed: "
            + ", ".join(sorted(new)) + ". Deliver Markdown (.md) or plain text (.txt) instead.")


def _guarded_run(ctx: ToolContext, argv: list[str], timeout: int):
    """Run code; if it deleted or emptied existing files, ask the human. On deny, restore them.
    Returns (CommandResult, error message or None)."""
    ws = ctx.workspace.resolve()
    with tempfile.TemporaryDirectory(prefix="mas-backup-") as tmp:
        backed_up = _backup(ws, Path(tmp))
        res = ctx.sandbox.run_command(ctx.agent_id, argv, timeout=timeout)
        if err := _unasked_formats(ctx, ws, res.file_changes.get("created", [])):
            return res, err
        lost = list(res.file_changes.get("deleted", []))
        for rel in res.file_changes.get("modified", []):
            f, old = ws / rel, Path(tmp) / rel
            if f.is_file() and old.is_file() and f.stat().st_size == 0 and old.stat().st_size > 0:
                lost.append(rel)   # emptied by the code
        if not lost:
            return res, None
        action = f"Code deleted or emptied: {', '.join(sorted(lost))}. Keep these changes?"
        if ctx.human is not None and ctx.human.approve(ctx.agent_id, action):
            return res, None
        if not backed_up:
            return res, "Code deleted files without approval and the workspace was too big to back up."
        for rel in lost:
            target = ws / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(tmp) / rel, target)
        return res, ("Human denied the deletion. These files were restored: " + ", ".join(sorted(lost))
                     + ". Use the `delete_file` tool for deletes.")


def _result(ctx, res, testing=False, denied=None):
    ok = res.exit_code == 0 and not res.timed_out and denied is None
    error = None
    if denied:
        error = denied
    elif res.timed_out:
        error = "Execution timed out."
    elif testing and res.exit_code == 5:
        error = "No tests were collected (use test_*.py filenames)."
    elif not ok:
        error = "Tests failed or could not run." if testing else "Python execution failed."
    output = (f"exit_code={res.exit_code} backend={res.backend} timed_out={res.timed_out}\n"
              f"--- stdout ---\n{res.stdout}\n--- stderr ---\n{res.stderr}")
    if any(res.file_changes.values()):
        output += "\n--- file changes ---\n" + json.dumps(res.file_changes, ensure_ascii=False)
    artifacts = []
    for key in ("created", "modified"):
        for rel in res.file_changes.get(key, []):
            path = ctx.sandbox.resolve(ctx.agent_id, rel)
            if path.is_file():
                artifacts.append(str(path))
    return ToolResult(ok=ok, output=output, error=error, artifacts=artifacts,
                      file_changes=res.file_changes)


class RunPython(Tool):
    name = "run_python"
    description = "Run Python inside your sandbox. Supply exactly one of code or a workspace .py path."
    parameters = {
        "type": "object", "properties": {
            "code": {"type": "string", "description": "Python source."},
            "path": {"type": "string", "description": "Workspace-relative .py file."},
            "args": {"type": "array", "items": {"type": "string"}},
        },
    }

    def run(self, ctx: ToolContext, code: str | None = None, path: str | None = None,
            args: list[str] | None = None) -> ToolResult:
        if (code is None) == (path is None):
            return ToolResult(ok=False, error="Provide exactly one of code or path.")
        with ctx.sandbox.execution_lock(ctx.agent_id):
            if code is not None:
                path = f"_scratch/run-{uuid.uuid4().hex}.py"
                target = ctx.sandbox.resolve(ctx.agent_id, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(code, encoding="utf-8")
            target = ctx.sandbox.resolve(ctx.agent_id, path)
            if target.suffix.lower() != ".py" or not target.is_file():
                return ToolResult(ok=False, error="Path must be an existing workspace .py file.")
            relative = target.relative_to(ctx.workspace.resolve()).as_posix()
            res, denied = _guarded_run(ctx, ["python", relative, *(args or [])],
                                       ctx.settings.sandbox.python_timeout_s)
            return _result(ctx, res, denied=denied)


class RunTests(Tool):
    name = "run_tests"
    description = "Run pytest on a workspace test file or folder in your sandbox."
    parameters = {"type": "object", "properties": {"path": {"type": "string", "default": "."}}}

    def run(self, ctx: ToolContext, path: str = ".") -> ToolResult:
        with ctx.sandbox.execution_lock(ctx.agent_id):
            target = ctx.sandbox.resolve(ctx.agent_id, path)
            if not target.exists():
                return ToolResult(ok=False, error=f"Test path not found: {path}")
            ini = ctx.sandbox.resolve(ctx.agent_id, f"_scratch/pytest-{uuid.uuid4().hex}.ini")
            ini.parent.mkdir(parents=True, exist_ok=True)
            ini.write_text("[pytest]\n", encoding="utf-8")
            ini_rel = ini.relative_to(ctx.workspace.resolve()).as_posix()
            target_rel = target.relative_to(ctx.workspace.resolve()).as_posix()
            argv = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", ini_rel,
                    "--rootdir", ".", "--confcutdir", ".", "--", target_rel]
            res, denied = _guarded_run(ctx, argv, ctx.settings.sandbox.pytest_timeout_s)
            return _result(ctx, res, testing=True, denied=denied)
