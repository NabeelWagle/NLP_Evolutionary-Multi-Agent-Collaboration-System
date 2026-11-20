"""Per-agent directories and bounded local/container execution.

Local mode is for trusted code. Docker never falls back to host execution.
"""
from __future__ import annotations

import subprocess
import sys
import os
import re
import signal
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .artifacts import snapshot, diff
from .formats import on_request_extension, requested_formats, unsupported_document_extension


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Allow only basic process settings; do not inherit application credentials."""
    names = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "PYTHONIOENCODING")
    env = {key: os.environ[key] for key in names if key in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    env.update(extra or {})
    return env


GUARD_DIR = Path(__file__).resolve().parent / "guard"   # sitecustomize.py: workspace-only file access


class SandboxViolation(PermissionError):
    pass


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    backend: str = "local"
    file_changes: dict[str, list[str]] = field(default_factory=dict)


class SandboxManager:
    def __init__(self, root: Path, settings=None):
        self.root = (Path(root) / "agents").resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()
        self.allowed_formats: set[str] = set()   # on-request formats (HTML) allowed for the current request

    # ---- formats the human asked for / approved in the current request -------------------------------
    def begin_request(self, text: str) -> None:
        """New human request: forget earlier approvals, allow what this request names (e.g. 'HTML slides')."""
        self.allowed_formats = requested_formats(text)

    def note_human_text(self, text: str) -> None:
        """The human answered a question: formats named in the answer count as asked for."""
        self.allowed_formats |= requested_formats(text)

    def allow_format(self, ext: str) -> None:
        self.allowed_formats |= {ext.lower()} | ({".html", ".htm"} if ext.lower() in (".html", ".htm") else set())

    def needs_format_approval(self, agent_id: str, rel_path: str) -> str | None:
        """The extension if creating this NEW file needs the human's approval (HTML not asked for), else None."""
        ext = on_request_extension(rel_path)
        if not ext or ext in self.allowed_formats:
            return None
        try:
            if self.resolve(agent_id, rel_path).exists():
                return None   # editing an HTML file that already exists is fine
        except Exception:
            return None
        return ext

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

    def list_outputs(self, agent_id: str) -> list[tuple[str, int]]:
        """[(relative path, size)] of the agent's own files (not inbox copies or execution internals)."""
        ws = self.workspace(agent_id)
        out = []
        for path in sorted(ws.rglob("*")):
            rel = path.relative_to(ws)
            if (path.is_symlink() or not path.is_file() or rel.parts[0] in ("inbox", "_scratch")
                    or any(p.startswith(".") or p == "__pycache__" for p in rel.parts)
                    or unsupported_document_extension(path)):
                continue
            out.append((rel.as_posix(), path.stat().st_size))
        return out

    def share(self, from_agent: str, rel_path: str, to_agent: str) -> Path:
        """Explicitly copy a file from one agent's workspace into another's `inbox/<from_agent>/`.
        This is the ONLY sanctioned way data crosses sandboxes. The relative path is kept, so
        `pkg/app.py` and `tests/app.py` stay apart instead of overwriting each other."""
        import shutil

        src = self.resolve(from_agent, rel_path)
        if not src.is_file():
            raise FileNotFoundError(f"'{rel_path}' is not a file in {from_agent}'s workspace.")
        if extension := unsupported_document_extension(src):
            raise ValueError(f"Cannot share unsupported document format '{extension}'. Use .md or .txt.")
        rel = src.relative_to(self.workspace(from_agent).resolve()).as_posix()
        dst = self.resolve(to_agent, f"inbox/{from_agent}/{rel}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return dst

    def execution_lock(self, agent_id: str):
        self.workspace(agent_id)
        with self._locks_guard:
            return self._locks.setdefault(agent_id, threading.RLock())

    def run_command(self, agent_id: str, argv: list[str], timeout: int = 60, cwd: str = ".") -> CommandResult:
        """Serialize one agent's commands and track changes even on failure/timeout."""
        with self.execution_lock(agent_id):
            ws = self.workspace(agent_id)
            workdir = self.resolve(agent_id, cwd)
            before = snapshot(ws)
            backend = getattr(self.settings, "backend", "local")
            try:
                if not argv or not all(isinstance(arg, str) for arg in argv):
                    raise ValueError("Command must be a non-empty list of strings.")
                if timeout <= 0:
                    raise ValueError("Timeout must be positive.")
                if backend == "docker":
                    result = self._run_docker(agent_id, argv, timeout, workdir)
                elif backend == "local":
                    command = [sys.executable, *argv[1:]] if argv[0] == "python" else argv
                    tmp = ws / "_scratch" / "tmp"
                    tmp.mkdir(parents=True, exist_ok=True)
                    result = self._capture(command, workdir, timeout, clean_env({
                        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                        "PYTHONPATH": os.pathsep.join([str(GUARD_DIR), str(ws)]),   # guard loads first
                        "MAS_SANDBOX_ROOT": str(ws), "TMPDIR": str(tmp),
                    }), backend)
                else:
                    raise ValueError(f"Unknown sandbox backend: {backend}")
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                result = CommandResult(127, "", str(exc), backend=backend)
            result.file_changes = diff(before, snapshot(ws))
            return result

    def _capture(self, argv, workdir, timeout, env, backend) -> CommandResult:
        limit = getattr(self.settings, "output_limit_bytes", 65536)
        buffers = [bytearray(), bytearray()]
        truncated = [False, False]
        proc = subprocess.Popen(argv, cwd=workdir, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)

        def drain(stream, index):
            try:
                while True:
                    chunk = stream.read(8192)
                    if not chunk:
                        break
                    remaining = max(0, limit - len(buffers[index]))
                    buffers[index].extend(chunk[:remaining])
                    truncated[index] |= len(chunk) > remaining
            finally:
                stream.close()

        readers = [threading.Thread(target=drain, args=(stream, index), daemon=True)
                   for index, stream in enumerate((proc.stdout, proc.stderr))]
        for thread in readers:
            thread.start()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            # Also remove descendants left running after a successful parent exits.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            for thread in readers:
                thread.join(timeout=2)
        outputs = [bytes(data).decode("utf-8", errors="replace") +
                   ("\n...[output truncated]" if truncated[index] else "")
                   for index, data in enumerate(buffers)]
        return CommandResult(-1 if timed_out else proc.returncode, *outputs,
                             timed_out=timed_out, backend=backend)

    def _docker_env(self):
        # HOME is only for the host Docker CLI's context, never the container.
        return clean_env({"HOME": str(Path.home())})

    def _run_docker(self, agent_id, argv, timeout, workdir) -> CommandResult:
        import shutil
        executable = shutil.which("docker")
        if executable is None and Path("/Applications/Docker.app/Contents/Resources/bin/docker").is_file():
            executable = "/Applications/Docker.app/Contents/Resources/bin/docker"
        if executable is None:
            return CommandResult(127, "", "Docker is not installed; no local fallback.", backend="docker")
        env = self._docker_env()
        try:
            ready = subprocess.run([executable, "info", "--format", "{{.ServerVersion}}"],
                                   capture_output=True, timeout=10, env=env)
            if ready.returncode:
                return CommandResult(127, "", "Docker daemon is unavailable; start Docker Desktop.", backend="docker")
            image = getattr(self.settings, "docker_image", "mas-agent:latest")
            ready = subprocess.run([executable, "image", "inspect", image],
                                   capture_output=True, timeout=10, env=env)
            if ready.returncode:
                return CommandResult(127, "", f"Docker image {image!r} is missing; build it first.", backend="docker")
        except subprocess.TimeoutExpired:
            return CommandResult(127, "", "Docker readiness check timed out.", backend="docker")
        ws = self.workspace(agent_id).resolve()
        inner = Path("/workspace") / workdir.relative_to(ws)
        name = "mas-" + uuid.uuid4().hex
        uid = os.getuid() or 1000
        gid = os.getgid() if os.getuid() else 1000
        command = [executable, "run", "--rm", "--name", name,
                   "--cpus", str(getattr(self.settings, "docker_cpus", 1)),
                   "--memory", f"{getattr(self.settings, 'docker_memory_mb', 512)}m",
                   "--pids-limit", str(getattr(self.settings, "docker_pids_limit", 128)),
                   "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m",
                   "--mount", f"type=bind,src={ws},dst=/workspace",
                   "--workdir", str(inner), "--user", f"{uid}:{gid}",
                   "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONNOUSERSITE=1",
                   "--env", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "--env", "PYTHONPATH=/workspace"]
        if not getattr(self.settings, "network", False):
            command += ["--network", "none"]
        command += [image, *argv]
        result = None
        cleanup_error = ""
        try:
            result = self._capture(command, ws, timeout, env, "docker")
        finally:
            # Killing the CLI alone does not terminate the container.
            try:
                removed = subprocess.run([executable, "rm", "-f", name], capture_output=True,
                                         timeout=10, env=env)
                if removed.returncode:
                    exists = subprocess.run([executable, "container", "inspect", name],
                                            capture_output=True, timeout=10, env=env)
                    if exists.returncode == 0:
                        cleanup_error = f"Container cleanup failed: {name} may still be running."
            except (OSError, subprocess.TimeoutExpired):
                cleanup_error = f"Unable to verify container cleanup: {name}."
            if result is not None and cleanup_error:
                result.stderr += "\n" + cleanup_error
                if result.exit_code == 0:
                    result.exit_code = 1
        return result
