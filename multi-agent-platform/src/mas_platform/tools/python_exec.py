"""Python and pytest execution through the common sandbox boundary."""
from __future__ import annotations

import uuid
import json

from ..core.schemas import ToolResult
from .gateway import Tool, ToolContext


def _result(ctx, res, testing=False):
    ok = res.exit_code == 0 and not res.timed_out
    error = None
    if res.timed_out:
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
            res = ctx.sandbox.run_command(ctx.agent_id, ["python", relative, *(args or [])],
                                          timeout=ctx.settings.sandbox.python_timeout_s)
            return _result(ctx, res)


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
            res = ctx.sandbox.run_command(ctx.agent_id, argv,
                                         timeout=ctx.settings.sandbox.pytest_timeout_s)
            return _result(ctx, res, testing=True)
