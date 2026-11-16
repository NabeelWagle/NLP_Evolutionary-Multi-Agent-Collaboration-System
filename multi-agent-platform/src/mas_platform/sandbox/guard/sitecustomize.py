"""Workspace guard for the local (no-Docker) sandbox.

Python imports `sitecustomize` automatically at start-up. The local backend puts this folder first on
PYTHONPATH, so every Python process an agent runs (its scripts, pytest, and Python child processes)
installs an audit hook that:
  - allows writing, deleting and renaming only inside the agent's own workspace,
  - allows reading only the workspace, Python's own installation and read-only system folders,
    so other agents' folders and the project's .env (API key) stay out of reach,
  - blocks starting programs other than Python itself (e.g. `rm`, `cat`, shells).
Audit hooks cannot be removed from inside Python. Docker remains the stronger option.
"""
import os
import sys
import threading

_ROOT = os.environ.get("MAS_SANDBOX_ROOT")


def _install() -> None:
    real = os.path.realpath
    workspace = real(_ROOT)
    here = real(os.path.dirname(__file__))
    py_roots = {real(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, os.path.dirname(sys.executable))}
    system = ["/usr", "/System", "/Library", "/bin", "/sbin", "/etc", "/private/etc", "/dev", "/opt/homebrew",
              "/private/var/db/timezone", "/var/db/timezone"]
    readable = [workspace, here, *py_roots, *[real(p) for p in system]]
    python = {real(sys.executable), real(getattr(sys, "_base_executable", sys.executable))}
    busy = threading.local()

    def inside(path, roots):
        if isinstance(path, int):   # an already-open file descriptor
            return True
        try:
            path = os.fsdecode(os.fspath(path))
        except TypeError:
            return True
        full = real(path if os.path.isabs(path) else os.path.join(os.getcwd(), path))
        return any(full == r or full.startswith(r.rstrip(os.sep) + os.sep) for r in roots)

    def deny(what, path):
        raise PermissionError(f"Sandbox: {what} outside your workspace is not allowed: {path}")

    def check_read(path):
        if not inside(path, readable):
            deny("reading", path)

    devices = [real(d) for d in ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/fd")]

    def check_write(path):
        if not inside(path, [workspace, *devices]):
            deny("writing", path)

    def check_program(path):
        if path is None:
            return
        try:
            name = os.fsdecode(os.fspath(path))
        except TypeError:
            return
        if os.sep not in name:
            import shutil
            name = shutil.which(name) or name
        if real(name) not in python:
            raise PermissionError(f"Sandbox: running '{os.path.basename(name)}' is not allowed; "
                                  "use Python code or the file tools instead.")

    writes = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime", "os.truncate",
              "shutil.rmtree", "os.chflags", "os.setxattr", "os.removexattr"}
    pairs = {"os.rename", "os.link", "os.symlink", "shutil.copyfile", "shutil.copytree", "shutil.move"}
    reads = {"os.listdir", "os.scandir", "glob.glob", "glob.glob/2"}

    def hook(event, args):
        if getattr(busy, "on", False):
            return
        busy.on = True
        try:
            if event == "open":
                path, mode, flags = (list(args) + [None, None, None])[:3]
                writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
                    isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
                check_write(path) if writing else check_read(path)
            elif event in writes:
                check_write(args[0])
            elif event in pairs:
                if event in ("shutil.copyfile", "shutil.copytree"):
                    check_read(args[0])
                else:
                    check_write(args[0])
                check_write(args[1])
            elif event in reads:
                if args and args[0] is not None:
                    check_read(args[0])
            elif event == "subprocess.Popen":
                executable, argv = args[0], args[1]
                if executable is None and argv:
                    executable = argv if isinstance(argv, (str, bytes, os.PathLike)) else list(argv)[0]
                check_program(executable)
            elif event in ("os.exec", "os.posix_spawn", "os.spawn"):
                check_program(args[1] if event == "os.spawn" else args[0])
            elif event == "os.system":
                raise PermissionError("Sandbox: os.system is not allowed; use Python code instead.")
        finally:
            busy.on = False

    sys.addaudithook(hook)


if _ROOT:
    _install()
