"""Tool gateway: validates permissions and dispatches tool calls to implementations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from mas_platform.sandbox.manager import Sandbox
from mas_platform.tools.files import delete_file, list_files, read_file, write_file
from mas_platform.tools.python_exec import run_python


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, str]
    requires_approval: bool
    run: Callable[[Sandbox, dict], str]


def build_tool_map(python_timeout_s: float) -> dict[str, Tool]:
    def _run_python(sandbox: Sandbox, arguments: dict) -> str:
        return run_python(sandbox, arguments, timeout_s=python_timeout_s)

    tools = [
        Tool(
            name="list_files",
            description="List files in your private sandbox.",
            parameters={},
            requires_approval=False,
            run=list_files,
        ),
        Tool(
            name="read_file",
            description="Read a .md, .txt, or .py file from your sandbox.",
            parameters={"path": "relative path"},
            requires_approval=False,
            run=read_file,
        ),
        Tool(
            name="write_file",
            description="Create or replace a .md, .txt, or .py file in your sandbox.",
            parameters={"path": "relative path", "content": "full file text"},
            requires_approval=False,
            run=write_file,
        ),
        Tool(
            name="delete_file",
            description="Delete one file in your sandbox. This is a critical action.",
            parameters={"path": "relative path"},
            requires_approval=True,
            run=delete_file,
        ),
        Tool(
            name="run_python",
            description="Write optional code to a .py file and execute it in your sandbox. This is a critical action.",
            parameters={"code": "python source", "filename": "optional relative .py path"},
            requires_approval=True,
            run=_run_python,
        ),
    ]
    return {tool.name: tool for tool in tools}


def dispatch(tool: Tool, sandbox: Sandbox, arguments: dict) -> str:
    try:
        result = tool.run(sandbox, arguments)
    except Exception as exc:  # a tool bug should become a result, not a crash
        return f"error: {type(exc).__name__}: {exc}"
    if not isinstance(result, str):
        return "error: tool returned a non-text result"
    return result
