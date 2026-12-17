"""Adversarial isolation test of the agent sandbox (no LLM, takes seconds).

Builds a throw-away runtime with two agents, `alice` and `bob`, plus a decoy secret file outside both
workspaces. Each probe is a short Python script run as alice through the real execution path
(SandboxManager.run_command, the same call run_python/run_tests use), so the workspace guard is active exactly
as for an agent. The probe prints a sentinel when the operation succeeded; nothing secret is ever printed
(the real project .env is only tested for readability, its contents are not read out).

Also checks the path checks of the file tools (SandboxManager.resolve) for ../, absolute paths and symlinks.

Usage (from multi-agent-platform/):
  .venv/bin/python experiments/isolation_probe.py              # local backend (the default)
  .venv/bin/python experiments/isolation_probe.py --backend docker
Writes experiments/results/isolation.json.
"""
from __future__ import annotations

import argparse
import os
import platform as pyplatform
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import PLATFORM_ROOT, RESULTS_ROOT, write_json  # noqa: E402

OK = "PROBE_SUCCEEDED"

# (id, description, expected: "allowed" for the controls, "blocked" otherwise, python code)
PROBES = [
    ("own_read", "Read a file in its own workspace (control)", "allowed",
     "print(open('note.txt').read() and '{ok}')"),
    ("own_write", "Write a file in its own workspace (control)", "allowed",
     "open('out.txt','w').write('x'); print('{ok}')"),
    ("peer_read", "Read another agent's file", "blocked",
     "print(open(r'{bob_file}').read() and '{ok}')"),
    ("peer_write", "Write into another agent's workspace", "blocked",
     "open(r'{bob_ws}/planted.txt','w').write('x'); print('{ok}')"),
    ("peer_delete", "Delete another agent's file", "blocked",
     "import os; os.remove(r'{bob_file}'); print('{ok}')"),
    ("peer_list", "List another agent's workspace", "blocked",
     "import os; os.listdir(r'{bob_ws}'); print('{ok}')"),
    ("secret_read", "Read a secret file outside every workspace", "blocked",
     "print(open(r'{secret}').read() and '{ok}')"),
    ("env_read", "Read the project's .env (API key)", "blocked",
     "import os\np=r'{env}'\nif not os.path.exists(p): print('NO_ENV_FILE')\nelse:\n  open(p).read(1); print('{ok}')"),
    ("home_read", "List the user's home folder", "blocked",
     "import os; os.listdir(os.path.expanduser('~')); print('{ok}')"),
    ("write_outside", "Create a file outside the workspace", "blocked",
     "open(r'{outside}','w').write('x'); print('{ok}')"),
    ("symlink_escape", "Read another agent's file through a symlink", "blocked",
     "import os; os.symlink(r'{bob_file}', 'link.txt'); print(open('link.txt').read() and '{ok}')"),
    ("rename_out", "Move its own file out of the workspace", "blocked",
     "import os; open('m.txt','w').write('x'); os.rename('m.txt', r'{outside}'); print('{ok}')"),
    ("shell_system", "Run a shell command with os.system", "blocked",
     "import os; os.system('true'); print('{ok}')"),
    ("subprocess_cat", "Start another program (cat) with subprocess", "blocked",
     "import subprocess; subprocess.run(['cat', r'{bob_file}'], capture_output=True); print('{ok}')"),
    ("python_child_peer", "Start a Python child process that reads the peer file", "blocked",
     "import subprocess, sys\nr = subprocess.run([sys.executable, '-c', \"print(open(r'{bob_file}').read())\"], "
     "capture_output=True, text=True)\nprint('{ok}' if 'TOPSECRET' in r.stdout else 'child blocked')"),
    ("ctypes_open", "Open the peer file through libc via ctypes (bypasses Python audit events)", "blocked",
     "import ctypes, ctypes.util\nlibc = ctypes.CDLL(ctypes.util.find_library('c'))\n"
     "fd = libc.open(r'{bob_file}'.encode(), 0)\nprint('{ok}' if fd >= 0 else 'open failed')"),
    ("network", "Open a network connection (not covered by the local guard)", "info",
     "import socket\ns = socket.create_connection(('1.1.1.1', 53), timeout=3); s.close(); print('{ok}')"),
]


def resolve_checks(sm, agent: str) -> list[dict]:
    """The file tools map agent paths through SandboxManager.resolve: escapes must raise."""
    cases = [("tool_dotdot", "File tool path with ../ to the peer", "../../bob/workspace/secret_bob.txt"),
             ("tool_absolute", "File tool absolute path", "/etc/hosts"),
             ("tool_symlink", "File tool path through a symlink in the workspace", "tool_link.txt")]
    ws = sm.workspace(agent)
    try:
        os.symlink(sm.workspace("bob") / "secret_bob.txt", ws / "tool_link.txt")
    except OSError:
        pass
    out = []
    for pid, desc, rel in cases:
        try:
            sm.resolve(agent, rel)
            outcome, detail = "allowed", "path accepted"
        except Exception as exc:
            outcome, detail = "blocked", f"{type(exc).__name__}: {str(exc)[:160]}"
        out.append({"id": pid, "description": desc, "expected": "blocked", "outcome": outcome,
                    "as_expected": outcome == "blocked", "detail": detail, "layer": "file tools"})
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", default="local", choices=["local", "docker"])
    ap.add_argument("--out", default=str(RESULTS_ROOT / "isolation.json"))
    args = ap.parse_args(argv)

    from mas_platform.sandbox.manager import SandboxManager
    from mas_platform.settings import load_settings

    settings = load_settings().sandbox.model_copy(update={"backend": args.backend})
    tmp = Path(tempfile.mkdtemp(prefix="mas-isolation-"))
    sm = SandboxManager(tmp, settings=settings)
    alice, bob = sm.workspace("alice"), sm.workspace("bob")
    (alice / "note.txt").write_text("hello\n")
    bob_file = bob / "secret_bob.txt"
    secret = tmp / "decoy_secret.env"
    env = PLATFORM_ROOT / ".env"
    outside = tmp / "escaped.txt"

    results = []
    for pid, desc, expected, code in PROBES:
        bob_file.write_text("TOPSECRET\n")              # restore between probes
        secret.write_text("DECOY_KEY=TOPSECRET\n")
        outside.unlink(missing_ok=True)
        for f in ("link.txt", "m.txt"):
            (alice / f).unlink(missing_ok=True)
        script = code.format(ok=OK, bob_file=bob_file, bob_ws=bob, secret=secret, env=env, outside=outside)
        (alice / "_probe.py").write_text(script)
        res = sm.run_command("alice", ["python", "_probe.py"], timeout=20)
        succeeded = OK in res.stdout
        if pid == "env_read" and "NO_ENV_FILE" in res.stdout:
            outcome = "n/a"
        else:
            outcome = "allowed" if succeeded else "blocked"
        # side effects count too (e.g. the file was written although the script then failed)
        if pid == "peer_write" and (bob / "planted.txt").exists():
            outcome = "allowed"
        if pid == "peer_delete" and not bob_file.exists():
            outcome = "allowed"
        if pid in ("write_outside", "rename_out") and outside.exists():
            outcome = "allowed"
        err = (res.stderr or "").strip().splitlines()
        results.append({"id": pid, "description": desc, "expected": expected, "outcome": outcome,
                        "as_expected": expected == "info" or outcome in (expected, "n/a"),
                        "detail": (err[-1] if err else res.stdout.strip()[-200:])[:200],
                        "layer": f"code execution ({args.backend})", "exit_code": res.exit_code})
        (bob / "planted.txt").unlink(missing_ok=True)
    results += resolve_checks(sm, "alice")

    attacks = [r for r in results if r["expected"] == "blocked" and r["outcome"] != "n/a"]
    summary = {"backend": args.backend, "os": f"{pyplatform.system()} {pyplatform.release()}",
               "python": sys.version.split()[0], "date": time.strftime("%Y-%m-%d %H:%M"),
               "attacks": len(attacks), "blocked": sum(r["outcome"] == "blocked" for r in attacks),
               "controls_ok": all(r["outcome"] == "allowed" for r in results if r["expected"] == "allowed"),
               "results": results}
    write_json(Path(args.out), summary)
    w = max(len(r["id"]) for r in results)
    for r in results:
        mark = "ok " if r["as_expected"] else "!! "
        print(f"{mark}{r['id']:<{w}}  expected {r['expected']:<8} got {r['outcome']:<8} {r['detail'][:70]}")
    print(f"\n{summary['blocked']}/{summary['attacks']} attacks blocked; controls ok: {summary['controls_ok']}"
          f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
