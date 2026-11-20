"""Tool gateway: tool base class, permission checks, HITL approval for critical tools, dispatch.

How to add a tool (Member 3 - JI Guangning):
    class MyTool(Tool):
        name = "my_tool"
        description = "What it does (the LLM reads this)."
        parameters = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
        critical = False          # True => human must approve before it runs
        def run(self, ctx: ToolContext, x: str) -> ToolResult: ...
    then add it to `default_tools()` in tools/__init__.py and to an agent's `tools:` in configs/agents.yaml.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.schemas import ToolResult

if TYPE_CHECKING:
    from ..human.approvals import HumanInterface
    from ..sandbox.manager import SandboxManager
    from ..settings import Settings


@dataclass
class ToolContext:
    """Everything a tool needs to act on behalf of one agent."""
    agent_id: str
    workspace: Path                       # the agent's private sandbox folder
    sandbox: "SandboxManager"
    settings: "Settings"
    human: "HumanInterface | None" = None
    task_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Tool:
    name: str = ""
    description: str = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    critical: bool = False               # requires human approval (delete, push, ...)

    def run(self, ctx: ToolContext, **kwargs: Any) -> ToolResult:  # pragma: no cover - interface
        raise NotImplementedError

    def schema(self) -> dict[str, Any]:
        """OpenAI-compatible function schema (DeepSeek uses the same format)."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def describe_call(self, args: dict[str, Any]) -> str:
        """Human-readable summary shown in approval prompts. Override for nicer text."""
        return f"{self.name}({args})"


class ToolGateway:
    def __init__(self, tools: list[Tool] | None = None):
        self._tools: dict[str, Tool] = {}
        self.call_log: list[dict[str, Any]] = []
        for t in tools or []:
            self.register(t)

    def register(self, tool: Tool) -> None:
        if not tool.name:
            raise ValueError(f"{tool!r} has no name")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self, allowed: list[str]) -> list[dict[str, Any]]:
        return [self._tools[n].schema() for n in allowed if n in self._tools]

    def dispatch(self, ctx: ToolContext, name: str, args: dict[str, Any], allowed: list[str]) -> ToolResult:
        t0 = time.time()
        result = self._dispatch(ctx, name, args, allowed)
        logged_args = dict(args)
        if name == "git_push" and "remote_url" in logged_args:
            from .git import _scrub
            logged_args["remote_url"] = _scrub(str(logged_args["remote_url"]))
        self.call_log.append({
            "agent": ctx.agent_id, "task": ctx.task_id, "tool": name, "args": logged_args,
            "ok": result.ok, "error": result.error, "artifacts": result.artifacts,
            "file_changes": result.file_changes, "duration_s": round(time.time() - t0, 3),
        })
        return result

    def _dispatch(self, ctx: ToolContext, name: str, args: dict[str, Any], allowed: list[str]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(ok=False, error=f"Unknown tool '{name}'. Available: {allowed}")
        if name not in allowed:
            return ToolResult(ok=False, error=f"Agent '{ctx.agent_id}' is not permitted to use '{name}'.")
        if "_raw" in args:
            return ToolResult(ok=False, error=f"Arguments were not valid JSON: {args['_raw'][:200]}")
        critical = tool.critical or name in getattr(ctx.settings.human, "critical_tools", [])
        description = tool.describe_call(args)
        if not critical and _wipes_file(ctx, name, args):   # emptying a file is as bad as deleting it
            critical = True
            description = f"EMPTY file '{args.get('path')}' (all its content would be removed)"
        new_format = _new_format_file(ctx, name, args)       # HTML the human didn't ask for -> ask first
        try:
            if new_format:
                path, ext = new_format
                if ctx.human is None or not ctx.human.approve(
                        ctx.agent_id, f"Create {ext[1:].upper()} file '{path}' (not Markdown/text). "
                                      f"Allow {ext[1:].upper()} for this task?"):
                    return ToolResult(ok=False, error=f"The human did not ask for {ext} and declined it: deliver "
                                                      "it as Markdown (.md) or plain text (.txt) instead.")
                ctx.sandbox.allow_format(ext)
            if critical:
                if ctx.human is None:
                    return ToolResult(ok=False, error="Human approval is required but no approval interface is available.")
                if not ctx.human.approve(ctx.agent_id, description):
                    return ToolResult(ok=False, error="Human denied permission for this action.")
            return tool.run(ctx, **args)
        except TypeError as e:  # wrong/missing arguments from the LLM
            return ToolResult(ok=False, error=f"Bad arguments for {name}: {e}")
        except Exception as e:  # never let a tool crash the agent
            return ToolResult(ok=False, error=f"{type(e).__name__}: {e}")


def _new_format_file(ctx: ToolContext, name: str, args: dict[str, Any]) -> tuple[str, str] | None:
    """(path, ext) if this call would create a new file in a format the human must ask for or approve."""
    key = {"write_file": "path", "append_file": "path", "copy_files": "destination"}.get(name)
    path = args.get(key) if key else None
    check = getattr(getattr(ctx, "sandbox", None), "needs_format_approval", None)
    if not isinstance(path, str) or check is None:
        return None
    ext = check(ctx.agent_id, path)
    return (path, ext) if ext else None


def _wipes_file(ctx: ToolContext, name: str, args: dict[str, Any]) -> bool:
    """True if write_file/update_file would leave an existing, non-empty file empty."""
    if name not in ("write_file", "update_file") or not isinstance(args.get("path"), str):
        return False
    try:
        p = ctx.sandbox.resolve(ctx.agent_id, args["path"])
        if not p.is_file():
            return False
        before = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False
    if not before.strip():
        return False
    if name == "write_file":
        after = str(args.get("content") or "")
    else:
        old, new = str(args.get("old") or ""), str(args.get("new") or "")
        after = before.replace(old, new, 1) if old and old in before else before
    return not after.strip()
