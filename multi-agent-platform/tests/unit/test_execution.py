"""Execution and artifact regressions. All local code here is trusted test code."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_platform.sandbox import SandboxManager
from mas_platform.sandbox.artifacts import snapshot, diff
from mas_platform.tools import ToolContext, ToolGateway, default_tools
from mas_platform.tools.python_exec import RunPython, RunTests


@pytest.fixture
def ctx(settings):
    settings.sandbox.backend = "local"
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    return ToolContext("coder", sb.workspace("coder"), sb, settings)


def test_python_validation_and_syntax_error(ctx):
    tool = RunPython()
    for args in ({}, {"code": "", "path": "a.py"}, {"path": "missing.py"}, {"path": "a.txt"}):
        assert not tool.run(ctx, **args).ok
    assert not tool.run(ctx, code="this is invalid python !").ok
    result = tool.run(ctx, code="import sys; print(sys.argv[1])", args=["hello; no shell"])
    assert result.ok and "hello; no shell" in result.output
    tool.run(ctx, code="print(2)")
    assert len(list((ctx.workspace / "_scratch").glob("run-*.py"))) == 3


def test_python_artifacts_on_success_and_failure(ctx):
    (ctx.workspace / "changed.md").write_text("old")
    original = (ctx.workspace / "changed.md").stat()
    (ctx.workspace / "deleted.md").write_text("delete")
    result = RunPython().run(ctx, code="from pathlib import Path\nPath('changed.md').write_text('new')\nPath('created.md').write_text('created')\nPath('deleted.md').unlink()\nraise RuntimeError('after writing')")
    assert not result.ok
    assert result.file_changes == {"created": ["created.md"], "modified": ["changed.md"], "deleted": ["deleted.md"]}
    assert set(result.artifacts) == {str(ctx.workspace / "created.md"), str(ctx.workspace / "changed.md")}
    os.utime(ctx.workspace / "changed.md", ns=(original.st_atime_ns, original.st_mtime_ns))
    # Timestamp is irrelevant: content hashes also detect equal-sized changes.
    before = snapshot(ctx.workspace)
    (ctx.workspace / "changed.md").write_text("OLD")
    os.utime(ctx.workspace / "changed.md", ns=(original.st_atime_ns, original.st_mtime_ns))
    assert diff(before, snapshot(ctx.workspace))["modified"] == ["changed.md"]


def test_snapshot_ignores_symlinks_and_internal_files(ctx, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    (ctx.workspace / "link.txt").symlink_to(outside)
    for folder in (".git", ".venv", "_scratch", "__pycache__", ".pytest_cache"):
        directory = ctx.workspace / folder
        directory.mkdir()
        (directory / "file.txt").write_text("internal")
    assert snapshot(ctx.workspace) == {}


def test_pytest_pass_fail_empty_and_config_isolation(ctx, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "--not-an-option")
    monkeypatch.setenv("PYTEST_PLUGINS", "nonexistent_plugin")
    (ctx.workspace / "pytest.ini").write_text("[pytest]\naddopts=--bad-option\n")
    (ctx.workspace / "conftest.py").write_text("import pytest\n@pytest.fixture\ndef answer(): return 42\n")
    (ctx.workspace / "test_answer.py").write_text("def test_answer(answer):\n    assert answer == 42\n")
    result = RunTests().run(ctx, path="test_answer.py")
    assert result.ok, result.output
    assert "1 passed" in result.output
    (ctx.workspace / "test_answer.py").write_text("def test_wrong(): assert False\n")
    result = RunTests().run(ctx, path="test_answer.py")
    assert not result.ok and "1 failed" in result.output
    (ctx.workspace / "empty").mkdir()
    assert "No tests" in RunTests().run(ctx, path="empty").error
    assert not RunTests().run(ctx, path="missing").ok


def test_timeout_kills_child_and_preserves_output_and_files(ctx):
    ctx.settings.sandbox.python_timeout_s = 0.4
    code = """import subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
Path('child.pid').write_text(str(child.pid))
Path('partial.md').write_text('partial')
print('before timeout', flush=True)
time.sleep(60)
"""
    started = time.monotonic()
    result = RunPython().run(ctx, code=code)
    assert not result.ok and "timed out" in result.error
    assert "before timeout" in result.output and "partial.md" in result.file_changes["created"]
    assert time.monotonic() - started < 5
    child = int((ctx.workspace / "child.pid").read_text())
    # A terminated child can briefly be a zombie until the OS reaps it.
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True)
    assert not state.stdout.strip() or state.stdout.strip().startswith("Z")


def test_output_is_bounded_and_infinite_output_terminates(ctx):
    ctx.settings.sandbox.output_limit_bytes = 1024
    result = RunPython().run(ctx, code="import sys\nprint('x'*100000)\nprint('y'*100000, file=sys.stderr)")
    assert result.ok and result.output.count("output truncated") == 2
    assert len(result.output) < 2300
    ctx.settings.sandbox.python_timeout_s = 0.3
    result = RunPython().run(ctx, code="while True: print('x'*8192, flush=True)")
    assert not result.ok and "output truncated" in result.output and len(result.output) < 2400


def test_commands_same_agent_serial_different_agents_parallel(ctx, monkeypatch):
    active = set()
    guard = threading.Lock()
    peak = []
    def capture(argv, workdir, *args):
        agent = workdir.parent.name
        with guard:
            assert agent not in active
            active.add(agent)
            peak.append(len(active))
        time.sleep(0.1)
        with guard:
            active.remove(agent)
        from mas_platform.sandbox.manager import CommandResult
        return CommandResult(0, "ok", "")
    monkeypatch.setattr(ctx.sandbox, "_capture", capture)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda agent: ctx.sandbox.run_command(agent, ["python", "-V"]), ["a", "a", "b", "b"]))
    assert max(peak) == 2


def test_run_python_logs_changes_and_does_not_expose_keys(ctx, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-model-key")
    monkeypatch.setenv("GITHUB_TOKEN", "fake-git-key")
    gateway = ToolGateway(default_tools())
    result = gateway.dispatch(ctx, "run_python", {"code": "import os\nfrom pathlib import Path\nassert os.getenv('LLM_API_KEY') is None\nassert os.getenv('GITHUB_TOKEN') is None\nPath('result.md').write_text('ok')"}, ["run_python"])
    assert result.ok
    assert gateway.call_log[-1]["file_changes"]["created"] == ["result.md"]


def test_docker_missing_daemon_and_image_never_run_local(ctx, monkeypatch):
    import shutil
    ctx.settings.sandbox.backend = "docker"
    monkeypatch.setattr(shutil, "which", lambda _: None)
    monkeypatch.setattr(Path, "is_file", lambda self: False if str(self).startswith('/Applications/Docker.app') else self.exists())
    result = ctx.sandbox.run_command("coder", ["python", "-c", "print('host')"])
    assert result.backend == "docker" and result.exit_code != 0 and "not installed" in result.stderr
    monkeypatch.setattr(shutil, "which", lambda _: "/fake/docker")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    result = ctx.sandbox.run_command("coder", ["python", "-V"])
    assert "daemon" in result.stderr
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: SimpleNamespace(returncode=0 if argv[1] == "info" else 1))
    result = ctx.sandbox.run_command("coder", ["python", "-V"])
    assert "missing" in result.stderr


def test_docker_flags_and_cleanup_on_timeout(ctx, monkeypatch):
    import shutil
    from mas_platform.sandbox.manager import CommandResult
    ctx.settings.sandbox.backend = "docker"
    monkeypatch.setattr(shutil, "which", lambda _: "/fake/docker")
    commands = []
    def run(argv, **kwargs):
        commands.append(argv)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    def capture(argv, *args):
        commands.append(argv)
        return CommandResult(-1, "partial", "", timed_out=True, backend="docker")
    monkeypatch.setattr(ctx.sandbox, "_capture", capture)
    result = ctx.sandbox.run_command("coder", ["python", "-V"])
    assert result.timed_out
    argv = next(c for c in commands if c[1] == "run")
    assert argv[argv.index("--network") + 1] == "none"
    assert "--read-only" in argv and "no-new-privileges" in argv and "ALL" in argv
    assert int(argv[argv.index("--user") + 1].split(":")[0]) != 0
    assert argv[argv.index("--memory") + 1] == "512m"
    assert argv[argv.index("--pids-limit") + 1] == "128"
    assert float(argv[argv.index("--cpus") + 1]) == 1
    assert argv[argv.index("--mount") + 1] == f"type=bind,src={ctx.workspace.resolve()},dst=/workspace"
    assert commands[-1][1:3] == ["rm", "-f"]


def test_mock_task_generates_tests_and_report(settings):
    from mas_platform.app import build_platform
    from mas_platform.llm import MockLLMClient, LLMResponse, ToolCall
    from mas_platform.core.schemas import Task
    settings.sandbox.backend = "local"
    steps = [
        ("write_file", {"path": "maths.py", "content": "def add(a,b): return a+b\n"}),
        ("write_file", {"path": "test_maths.py", "content": "from maths import add\ndef test_add(): assert add(2,3)==5\n"}),
        ("run_tests", {"path": "test_maths.py"}),
        ("run_python", {"code": "from pathlib import Path\nfrom maths import add\nPath('report.md').write_text(f'# Result\\n{add(2,3)}')"}),
    ]
    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"tested code", "lesson":"run tests before reporting", "tags":["code"]}')
        replies = [m for m in messages if m["role"] == "tool"]
        if replies:
            assert not replies[-1]["content"].startswith("ERROR"), replies[-1]["content"]
        i = len(replies)
        name, args = steps[i] if i < len(steps) else ("finish", {"answer": "report.md ready", "success": True})
        return LLMResponse(content="", tool_calls=[ToolCall(id=f"c{i}", name=name, arguments=args)])
    platform = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    agent = platform.registry.get("coder")
    task = Task(goal="Create and test addition, write a Markdown report", assignee="coder")
    outcome = agent.run_task(task)
    assert outcome.success, outcome.error
    assert (agent.workspace / "report.md").read_text() == "# Result\n5"
    artifacts = platform.controller._artifacts_from_log(task)
    assert str(agent.workspace / "report.md") in artifacts
    entries = [e for e in agent.gateway.call_log if e["tool"] == "run_python"]
    assert entries[-1]["file_changes"]["created"] == ["report.md"]


def test_partial_failed_outputs_remain_in_task_artifacts(settings):
    from mas_platform.app import build_platform
    from mas_platform.core.schemas import Task
    from mas_platform.llm import MockLLMClient, LLMResponse
    platform = build_platform(settings=settings, llm=MockLLMClient(lambda *args: LLMResponse(content="{}")), human_mode="auto_approve")
    agent = platform.registry.get("coder")
    task = Task(goal="partial failure", assignee="coder")
    ctx = ToolContext("coder", agent.workspace, platform.sandbox, settings, task_id=task.id)
    result = agent.gateway.dispatch(ctx, "run_python", {"code": "from pathlib import Path\nPath('partial.md').write_text('partial')\nraise RuntimeError('failure')"}, ["run_python"])
    assert not result.ok
    assert str(agent.workspace / "partial.md") in platform.controller._artifacts_from_log(task)
    (agent.workspace / "partial.md").unlink()
    assert platform.controller._artifacts_from_log(task) == set()
