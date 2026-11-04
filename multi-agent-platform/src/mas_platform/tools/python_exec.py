"""Runs Python inside an agent sandbox and returns stdout, stderr, and the exit code."""

from __future__ import annotations

import os
import subprocess
import sys

from mas_platform.core.schemas import clip
from mas_platform.sandbox.manager import Sandbox


def run_python(sandbox: Sandbox, arguments: dict, timeout_s: float) -> str:
    code = arguments.get("code")
    filename = arguments.get("filename") or arguments.get("path") or "_run.py"
    if not isinstance(filename, str):
        return "error: filename must be a string"
    try:
        script = sandbox.resolve(filename)
    except (ValueError, PermissionError) as exc:
        return f"error: {exc}"
    if script.suffix.lower() != ".py":
        return "error: only .py files can be executed"
    if code is not None:
        if not isinstance(code, str) or not code.strip():
            return "error: code must be a non-empty string"
        if len(code) > 200_000:
            return "error: code too large"
        try:
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(code, encoding="utf-8")
        except OSError as exc:
            return f"error: {exc}"
    if not script.is_file():
        return "error: file not found"
    try:
        completed = subprocess.run(
            [sys.executable, "-I", str(script)],
            cwd=sandbox.root,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=_scrub_env(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "error: python timed out"
    except OSError as exc:
        return f"error: {exc}"
    stdout = clip(completed.stdout or "")
    stderr = clip(completed.stderr or "")
    return f"exit_code={completed.returncode}\nstdout:\n{stdout}\nstderr:\n{stderr}"


def _scrub_env() -> dict[str, str]:
    blocked = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if any(token in upper for token in blocked):
            continue
        env[key] = value
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env
