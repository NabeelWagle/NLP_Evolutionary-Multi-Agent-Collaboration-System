"""Creates and isolates private per-agent workspaces.

Current (baseline) isolation: each agent gets runtime/agents/<id>/workspace and every path
an agent touches is resolved *inside* that folder (no "../" escapes, no absolute paths).

TODO(Member 3 - JI Guangning): stronger isolation — run code in a Docker container per agent
(docker/Dockerfile.agent) with the workspace mounted, no network by default, CPU/mem limits;
keep this class's public API the same so tools don't change.
"""
from __future__ import annotations

import subprocess
import sys
import os
import re
from dataclasses import dataclass
from pathlib import Path


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Allow only basic process settings; do not inherit application credentials."""
    names = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "PYTHONIOENCODING")
    env = {key: os.environ[key] for key in names if key in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    env.update(extra or {})
    return env


class SandboxViolation(PermissionError):
    pass


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    backend: str = "local"


class SandboxManager:
    def __init__(self, root: Path, settings=None):
        self.root = (Path(root) / "agents").resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings = settings

    def agent_dir(self, agent_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", agent_id):
            raise SandboxViolation("Invalid agent ID: use letters, digits, underscores or hyphens.")
        d = self.root / agent_id
        if d.is_symlink() or d.resolve().parent != self.root:
            raise SandboxViolation("Agent directory must not be a symbolic link.")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def workspace(self, agent_id: str) -> Path:
        ws = self.agent_dir(agent_id) / "workspace"
        if ws.is_symlink() or ws.resolve().parent != self.agent_dir(agent_id):
            raise SandboxViolation("Workspace must not be a symbolic link.")
        ws.mkdir(parents=True, exist_ok=True)
        return ws

    def resolve(self, agent_id: str, rel_path: str) -> Path:
        """Map an agent-supplied path to a real path inside its workspace, or raise."""
        ws = self.workspace(agent_id).resolve()
        rel = str(rel_path or ".").replace("\\", "/")
        if Path(rel).is_absolute() or re.match(r"^[A-Za-z]:", rel) or ".." in Path(rel).parts:
            raise SandboxViolation(f"Path '{rel_path}' escapes the workspace.")
        # Reject symlinks even when their current target is inside this workspace.
        current = ws
        for part in Path(rel).parts:
            current = current / part
            if current.is_symlink():
                raise SandboxViolation(f"Symbolic links are not supported: {rel_path}")
        p = (ws / rel).resolve()
        if p != ws and ws not in p.parents:
            raise SandboxViolation(f"Path '{rel_path}' escapes the workspace of agent '{agent_id}'.")
        return p

    def share(self, from_agent: str, rel_path: str, to_agent: str) -> Path:
        """Explicitly copy a file from one agent's workspace into another's `inbox/`.
        This is the ONLY sanctioned way data crosses sandboxes."""
        import shutil

        src = self.resolve(from_agent, rel_path)
        dst = self.resolve(to_agent, f"inbox/{from_agent}/{src.name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return dst

    def run_command(self, agent_id: str, argv: list[str], timeout: int = 60, cwd: str = ".") -> CommandResult:
        """Run argv in the agent's workspace. Baseline: plain local subprocess.
        TODO(Member 3 - JI Guangning): stripped env + docker backend."""
        if argv and argv[0] == "python":
            argv = [sys.executable, *argv[1:]]
        try:
            p = subprocess.run(argv, cwd=self.resolve(agent_id, cwd), capture_output=True, text=True,
                               timeout=timeout, env=clean_env())
            return CommandResult(p.returncode, p.stdout, p.stderr)
        except subprocess.TimeoutExpired:
            return CommandResult(-1, "", "timeout", timed_out=True)
        except FileNotFoundError as e:
            return CommandResult(127, "", str(e))
