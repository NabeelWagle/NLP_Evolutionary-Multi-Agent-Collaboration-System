"""Files named in a delegated task are sent along with it (they used to stay with the delegator)."""
import pytest

from conftest import call
from mas_platform.app import build_platform
from mas_platform.core.schemas import AgentOutcome
from mas_platform.llm import LLMResponse, MockLLMClient


@pytest.fixture
def platform(settings):
    return build_platform(settings=settings, llm=MockLLMClient(), human_mode="auto_approve")


def _agents(platform):
    agents = platform.registry.all()
    return agents[0], agents[1]


def test_named_files_travel_with_the_delegated_task(platform):
    boss, worker = _agents(platform)
    ws = platform.sandbox.workspace(boss.id)
    (ws / "inbox" / "reporter").mkdir(parents=True)
    (ws / "inbox" / "reporter" / "research_memo.md").write_text("memo")
    (ws / "draft.md").write_text("draft")
    seen = {}

    def run(from_agent, to_agent, goal, depth):
        seen["goal"] = goal
        wws = platform.sandbox.workspace(to_agent)
        seen["memo"] = (wws / "inbox" / from_agent / "inbox" / "reporter" / "research_memo.md").read_text()
        seen["draft"] = (wws / "inbox" / from_agent / "draft.md").read_text()
        return AgentOutcome(task_id="t", agent_id=to_agent, success=True, answer="ok", steps=1)
    boss.delegate_fn = run
    out = boss._delegate(worker.id, "Fact-check inbox/reporter/research_memo.md and `draft.md`.", 0)
    assert out.ok and seen["memo"] == "memo" and seen["draft"] == "draft"
    assert f"inbox/{boss.id}/inbox/reporter/research_memo.md" in seen["goal"]
    assert f"inbox/{boss.id}/draft.md" in seen["goal"]


def test_bare_name_and_unsafe_or_missing_paths(platform):
    boss, worker = _agents(platform)
    ws = platform.sandbox.workspace(boss.id)
    (ws / "inbox" / "reporter").mkdir(parents=True)
    (ws / "inbox" / "reporter" / "research_memo.md").write_text("memo")
    goal = "Read research_memo.md; ignore ../secret.md, /etc/hosts.txt, missing.md and www.hkust.edu.hk"
    assert boss._files_mentioned(goal) == ["inbox/reporter/research_memo.md"]


def test_delegate_tool_end_to_end(platform):
    boss, worker = _agents(platform)
    (platform.sandbox.workspace(boss.id) / "notes.md").write_text("facts")
    worker_read = []

    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        first = messages[1]["content"]
        if "Files sent to you" in first:     # the worker sees the file and its path
            worker_read.append((platform.sandbox.workspace(worker.id) / "inbox" / boss.id / "notes.md").read_text())
            return call("finish", answer="checked", success=True)
        if any(m["role"] == "tool" for m in messages):
            return call("finish", answer="done", success=True)
        return call("delegate", agent_id=worker.id, task="Check notes.md")
    llm = MockLLMClient(script)
    for a in platform.registry.all():
        a.llm = llm
    boss.chat("check the notes with your teammate")
    assert worker_read == ["facts"]
