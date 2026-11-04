"""Spine tests. These use a scripted model and never call the network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mas_platform.app import build_controller
from mas_platform.core.schemas import RunRecord, SubTaskResult, TaskSpec
from mas_platform.evaluation.metrics import summarize
from mas_platform.human.approvals import HumanGate
from mas_platform.llm.client import ScriptedChatClient, completions_url, extract_json_object
from mas_platform.sandbox.manager import Sandbox
from mas_platform.settings import Settings
from mas_platform.tools.files import write_file
from mas_platform.tools.python_exec import run_python


def _roster(path: Path) -> Path:
    path.write_text(
        """
agents:
  - id: coder
    role: coder
    description: Writes and runs code.
    tools: [list_files, read_file, write_file, delete_file, run_python]
  - id: analyst
    role: analyst
    description: Writes markdown.
    tools: [list_files, read_file, write_file]
""",
        encoding="utf-8",
    )
    return path


def _settings(tmp_path: Path, roster: Path, **overrides) -> Settings:
    values = dict(
        project_root=tmp_path,
        llm_provider="deepseek",
        llm_api_key="",
        llm_base_url="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_timeout_s=30,
        llm_temperature=0.0,
        llm_max_tokens=256,
        runtime_dir=tmp_path / "runtime",
        max_agent_steps=4,
        max_subtasks=3,
        python_timeout_s=20,
        decompose=True,
        human_mode="auto",
        agents_config=roster,
    )
    values.update(overrides)
    return Settings(**values)


def test_completions_url_accepts_deepseek_roots():
    assert completions_url("https://api.deepseek.com") == "https://api.deepseek.com/chat/completions"
    assert completions_url("https://api.deepseek.com/v1/") == "https://api.deepseek.com/v1/chat/completions"
    assert (
        completions_url("https://example.com/v1/chat/completions")
        == "https://example.com/v1/chat/completions"
    )


def test_extract_json_object_from_fenced_text():
    text = 'Sure.\n```json\n{"type":"final","content":"done"}\n```'
    assert extract_json_object(text)["content"] == "done"


def test_sandbox_rejects_path_escape(tmp_path: Path):
    sandbox = Sandbox(tmp_path / "workspace")
    with pytest.raises(PermissionError):
        sandbox.resolve("../outside.txt")
    with pytest.raises(ValueError):
        sandbox.resolve("/etc/passwd")


def test_write_file_rejects_pdf_and_writes_markdown(tmp_path: Path):
    sandbox = Sandbox(tmp_path / "workspace")
    rejected = write_file(sandbox, {"path": "notes.pdf", "content": "nope"})
    assert rejected.startswith("error:")
    written = write_file(sandbox, {"path": "notes.md", "content": "hello"})
    assert written == "wrote notes.md"
    assert (sandbox.root / "notes.md").read_text(encoding="utf-8") == "hello"


def test_run_python_prints_inside_sandbox(tmp_path: Path):
    sandbox = Sandbox(tmp_path / "workspace")
    result = run_python(
        sandbox,
        {"filename": "main.py", "code": "print(6)\n"},
        timeout_s=20,
    )
    assert "exit_code=0" in result
    assert "6" in result
    assert (sandbox.root / "main.py").is_file()


def test_direct_task_writes_file_and_remembers_it(tmp_path: Path):
    roster = _roster(tmp_path / "agents.yaml")
    settings = _settings(tmp_path, roster, decompose=False)
    llm = ScriptedChatClient(
        [
            json.dumps(
                {
                    "type": "tool",
                    "name": "write_file",
                    "arguments": {"path": "hello.md", "content": "hello"},
                }
            ),
            json.dumps({"type": "final", "content": "unique-marker-zebra"}),
        ]
    )
    controller = build_controller(settings=settings, llm=llm, decompose=False)
    record = controller.run_task(
        TaskSpec(
            id="hello",
            instruction="Write hello.md containing hello",
            expect_files=["hello.md"],
            expect_substrings={"hello.md": "hello"},
        )
    )
    assert record.goal_succeeded
    assert record.fatal_error is None
    assert (settings.runtime_dir / "sandboxes" / "coder" / "workspace" / "hello.md").is_file()

    follow = ScriptedChatClient(
        [json.dumps({"type": "final", "content": "used the last result"})]
    )
    second = build_controller(settings=settings, llm=follow, decompose=False)
    second.run_task(TaskSpec(id="again", instruction="Write hello.md again"))
    blob = json.dumps(follow.calls)
    assert "unique-marker-zebra" in blob


def test_bad_plan_falls_back_to_coder(tmp_path: Path):
    roster = _roster(tmp_path / "agents.yaml")
    settings = _settings(tmp_path, roster, decompose=True)
    llm = ScriptedChatClient(
        [
            "I cannot format that.",
            json.dumps({"type": "final", "content": "nothing to write"}),
        ]
    )
    controller = build_controller(settings=settings, llm=llm, decompose=True)
    record = controller.run_task(TaskSpec(id="fallback", instruction="Say hello in the final answer"))
    assert record.goal_succeeded
    assert record.subtasks[0].assignee == "coder"


def test_denied_delete_does_not_remove_the_file(tmp_path: Path):
    roster = _roster(tmp_path / "agents.yaml")
    settings = _settings(tmp_path, roster, decompose=False)
    sandbox_file = tmp_path / "runtime" / "sandboxes" / "coder" / "workspace"
    sandbox_file.mkdir(parents=True)
    (sandbox_file / "keep.md").write_text("stay", encoding="utf-8")
    llm = ScriptedChatClient(
        [
            json.dumps({"type": "tool", "name": "delete_file", "arguments": {"path": "keep.md"}}),
            json.dumps({"type": "final", "content": "left the file in place"}),
        ]
    )
    gate = HumanGate(ask_fn=lambda question: "no", approve_fn=lambda tool, arguments: False)
    controller = build_controller(settings=settings, llm=llm, gate=gate, decompose=False)
    record = controller.run_task(TaskSpec(id="keep", instruction="Delete keep.md"))
    assert record.goal_succeeded
    assert (sandbox_file / "keep.md").read_text(encoding="utf-8") == "stay"
    assert "delete_file" not in record.subtasks[0].tools_used


def test_summarize_reports_completion_and_time():
    records = [
        RunRecord(
            task_id="a",
            instruction="one",
            started_at="t",
            finished_at="t",
            elapsed_s=2.0,
            goal_succeeded=True,
            subtasks=[SubTaskResult(subtask_id="s1", assignee="coder", success=True, output="ok")],
            final_output="ok",
        ),
        RunRecord(
            task_id="b",
            instruction="two",
            started_at="t",
            finished_at="t",
            elapsed_s=4.0,
            goal_succeeded=False,
            fatal_error="RuntimeError: boom",
            subtasks=[SubTaskResult(subtask_id="s1", assignee="coder", success=False, output="")],
            final_output="boom",
        ),
    ]
    summary = summarize(records)
    assert summary["goal_completion_rate"] == 0.5
    assert summary["subtask_completion_rate"] == 0.5
    assert summary["fatal_crashes"] == 1
    assert summary["mean_elapsed_s"] == 3.0
