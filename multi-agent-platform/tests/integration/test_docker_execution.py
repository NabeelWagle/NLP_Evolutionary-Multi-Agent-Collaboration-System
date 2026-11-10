"""Opt-in tests using a real local Docker daemon and the prebuilt agent image."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from mas_platform.sandbox import SandboxManager
from mas_platform.settings import Settings
from mas_platform.tools import ToolContext
from mas_platform.tools.python_exec import RunPython, RunTests

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module")
def docker():
    executable = shutil.which("docker")
    if not executable and Path("/Applications/Docker.app/Contents/Resources/bin/docker").is_file():
        executable = "/Applications/Docker.app/Contents/Resources/bin/docker"
    if not executable:
        pytest.skip("Docker is not installed: real-container validation remains pending")
    def call(*args):
        return subprocess.run([executable, *args], capture_output=True, text=True, timeout=30)
    if call("info").returncode:
        pytest.skip("Docker daemon unavailable: real-container validation remains pending")
    if call("image", "inspect", "mas-agent:latest").returncode:
        pytest.skip("Build mas-agent:latest before real-container validation")
    return call


@pytest.fixture
def ctx(tmp_path, docker):
    settings = Settings()
    settings.sandbox.backend = "docker"
    sb = SandboxManager(tmp_path / "runtime", settings.sandbox)
    return ToolContext("coder", sb.workspace("coder"), sb, settings)


def test_container_nonroot_environment_readonly_and_artifacts(ctx, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    other = ctx.sandbox.workspace("writer")
    (other / "secret.txt").write_text("other agent secret")
    code = f"""import os
from pathlib import Path
assert os.getuid() != 0
assert os.getenv('LLM_API_KEY') is None and os.getenv('GITHUB_TOKEN') is None
assert not Path({str(other / 'secret.txt')!r}).exists()
assert not Path('/workspace/../writer/workspace/secret.txt').exists()
try:
    Path('/root-file').write_text('bad')
except OSError:
    pass
else:
    raise AssertionError('root filesystem is writable')
Path('/tmp/temporary.txt').write_text('allowed')
Path('result.md').write_text('container output')
print('isolated')
"""
    result = RunPython().run(ctx, code=code)
    assert result.ok, result.output
    assert "backend=docker" in result.output and "isolated" in result.output
    assert result.file_changes["created"] == ["result.md"]
    assert (ctx.workspace / "result.md").read_text() == "container output"
    assert (other / "secret.txt").read_text() == "other agent secret"


def test_real_pytest_success_failure_and_empty(ctx):
    (ctx.workspace / "test_math.py").write_text("def test_add(): assert 1 + 1 == 2\n")
    result = RunTests().run(ctx)
    assert result.ok, result.output
    assert "1 passed" in result.output
    (ctx.workspace / "test_math.py").write_text("def test_add(): assert False\n")
    assert not RunTests().run(ctx).ok
    (ctx.workspace / "empty").mkdir()
    assert "No tests" in RunTests().run(ctx, path="empty").error


def test_timeout_output_and_container_cleanup(ctx, docker):
    before = set(docker("ps", "-aq", "--filter", "name=mas-").stdout.split())
    ctx.settings.sandbox.python_timeout_s = 3
    ctx.settings.sandbox.output_limit_bytes = 1024
    result = RunPython().run(ctx, code="from pathlib import Path\nPath('partial.md').write_text('partial')\nwhile True: print('x'*8192, flush=True)")
    assert not result.ok and "timed out" in result.error
    assert "output truncated" in result.output and len(result.output) < 2400
    assert "partial.md" in result.file_changes["created"]
    after = set(docker("ps", "-aq", "--filter", "name=mas-").stdout.split())
    assert not (after - before)


def test_network_none_cannot_reach_control_service(ctx, docker):
    name = "mas-network-control-" + uuid.uuid4().hex
    started = docker("run", "-d", "--rm", "--name", name, "--network", "bridge", "mas-agent:latest",
                     "python", "-m", "http.server", "8080", "--bind", "0.0.0.0")
    assert started.returncode == 0, started.stderr
    try:
        ip = docker("inspect", "--format", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name).stdout.strip()
        probe = f"import socket; socket.create_connection(({ip!r},8080),timeout=2).close()"
        # Positive control proves this service really is reachable with networking.
        for attempt in range(5):
            positive = docker("run", "--rm", "--network", "bridge", "mas-agent:latest", "python", "-c", probe)
            if positive.returncode == 0:
                break
            time.sleep(0.2)
        assert positive.returncode == 0, positive.stderr
        result = RunPython().run(ctx, code=probe)
        assert not result.ok and "backend=docker" in result.output
    finally:
        docker("rm", "-f", name)


def test_unknown_image_does_not_fall_back(ctx):
    ctx.settings.sandbox.docker_image = "mas-image-that-does-not-exist:test"
    result = RunPython().run(ctx, code="from pathlib import Path; Path('host.txt').write_text('bad')")
    assert not result.ok and "missing" in result.output and not (ctx.workspace / "host.txt").exists()


def test_mock_controller_complete_workflow_in_docker(ctx):
    from mas_platform.app import build_platform
    from mas_platform.llm import MockLLMClient, LLMResponse, ToolCall
    from mas_platform.settings import load_settings
    settings = load_settings()
    settings.llm.provider = "mock"
    settings.runtime.root_dir = str(ctx.sandbox.root.parent)
    settings.sandbox = ctx.settings.sandbox
    settings.orchestration.negotiate = False
    settings.orchestration.max_retries = 0
    settings.orchestration.replan_on_failure = False
    steps = [
        ("write_file", {"path": "maths.py", "content": "def add(a,b): return a+b\n"}),
        ("write_file", {"path": "test_maths.py", "content": "from maths import add\ndef test_add(): assert add(2,3)==5\n"}),
        ("run_tests", {"path": "test_maths.py"}),
        ("run_python", {"code": "from pathlib import Path\nfrom maths import add\nPath('report.md').write_text(f'# Result\\n{add(2,3)}')"}),
    ]
    def script(messages, tools):
        if tools is None:
            if "planner" in messages[0]["content"]:
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"create, test, run and report","assignee":"coder","depends_on":[]}]}')
            return LLMResponse(content='{"summary":"tested code", "lesson":"test before execution", "tags":["code"]}')
        replies = [m for m in messages if m["role"] == "tool"]
        if replies:
            assert not replies[-1]["content"].startswith("ERROR"), replies[-1]["content"]
        i = len(replies)
        name, args = steps[i] if i < len(steps) else ("finish", {"answer": "report.md ready", "success": True})
        return LLMResponse(content="", tool_calls=[ToolCall(id=f"step{i}", name=name, arguments=args)])
    platform = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    report = platform.controller.run_goal("Write and test addition, run it, produce report.md")
    assert report.success, report.model_dump()
    result_path = platform.registry.get("coder").workspace / "report.md"
    assert result_path.read_text() == "# Result\n5"
    assert any(str(result_path) in task["artifacts"] for task in report.tasks)
    execution = [entry for entry in platform.gateway.call_log if entry["tool"] in {"run_python", "run_tests"}]
    assert len(execution) == 2 and all(entry["ok"] for entry in execution)
