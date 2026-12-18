"""Shared memory across teams and chats (memory.scope), provenance of recalled lessons, and lessons learned
from the human's corrections (offline, mock LLM)."""
import json

from conftest import call
from mas_platform.app import build_platform
from mas_platform.core.events import DEFAULT_GROUP
from mas_platform.core.runlog import runs_path
from mas_platform.llm import LLMResponse, MockLLMClient
from mas_platform.memory import (JsonMemoryStore, MemoryRecord, looks_like_correction, memory_file, origin,
                                 record_human_feedback)
from test_collaboration import RejectFirstPlan


def test_memory_file_per_scope(tmp_path):
    agents = tmp_path / "runtime" / "teams" / "newsroom" / "conversations" / "chat_1" / "agents"
    assert memory_file("chat", agents, "editor") == agents / "editor" / "memory.jsonl"
    assert memory_file("team", agents, "editor") == (
        tmp_path / "runtime" / "teams" / "newsroom" / "agents" / "editor" / "memory.jsonl").resolve()
    assert memory_file("role", agents, "editor") == (
        tmp_path / "runtime" / "memory" / "roles" / "editor" / "memory.jsonl").resolve()
    general = tmp_path / "runtime" / "agents"      # the general team has no teams/ folder
    assert memory_file("role", general, "coder") == (
        tmp_path / "runtime" / "memory" / "roles" / "coder" / "memory.jsonl").resolve()


def test_origin_names_team_and_chat(tmp_path):
    agents = tmp_path / "runtime" / "teams" / "fund" / "conversations" / "chat_9" / "agents"
    assert origin(agents) == {"team": "fund", "chat": "chat_9"}
    assert origin(tmp_path / "runtime" / "agents") == {"team": "general"}


def test_role_memory_is_shared_by_two_teams(tmp_path):
    a = memory_file("role", tmp_path / "runtime" / "teams" / "newsroom" / "agents", "fact_checker")
    b = memory_file("role", tmp_path / "runtime" / "teams" / "task_09" / "conversations" / "c" / "agents",
                    "fact_checker")
    assert a == b
    JsonMemoryStore("fact_checker", a).add(MemoryRecord(
        agent_id="fact_checker", task_goal="check a claim", success=False, summary="s",
        lesson="Check the medians before writing 'most'."))
    assert [r.lesson for r in JsonMemoryStore("fact_checker", b).all()] == ["Check the medians before writing 'most'."]


def test_human_feedback_becomes_a_failure_lesson(tmp_path):
    store = JsonMemoryStore("editor", tmp_path / "m.jsonl")
    assert record_human_feedback([store], "ok", "x", "revision") == 0          # too short to be a lesson
    n = record_human_feedback([store], "Do not say 'most students keep their cup 40+ times'; the median is 40.",
                              "fact-check the cup claim", "revision", {"run_id": "run_1", "team": "t"})
    [r] = store.all()
    assert n == 1 and not r.success and "human-feedback" in r.tags and r.metadata["human_feedback"] == "revision"
    assert "median is 40" in r.lesson and r.metadata["team"] == "t"


def test_correction_detection():
    assert looks_like_correction("Please revise before publishing: (1) the poll median is 40 ...")
    assert looks_like_correction("The quotes do not appear in the sources.")
    assert not looks_like_correction("Extend the meeting room booking system with an interactive dashboard.")
    assert not looks_like_correction("hi there")


def _script(messages, tools):
    first = messages[0]["content"]
    if tools is None:
        if "planner" in first:
            return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"X","assignee":"writer"}]}')
        return LLMResponse(content='{"summary":"done","lesson":"Write the notes as bullet points.","tags":[]}')
    return call("finish", answer="ok", success=True)


def test_rejected_plan_feedback_is_learned_by_the_coordinator(settings):
    human = RejectFirstPlan(default_answer="add a final check of the deliverable against the sources")
    p = build_platform(settings=settings, llm=MockLLMClient(_script), human=human)
    p.controller.run_goal("write notes")
    lessons = p.registry.get(p.controller.manager_id).memory.all()
    assert any(r.metadata.get("human_feedback") == "plan" and "final check" in r.lesson for r in lessons)


def test_revision_request_is_learned_by_every_agent(settings):
    p = build_platform(settings=settings, llm=MockLLMClient(_script), human_mode="auto_approve")
    assert p.learn_from_correction("Please revise the article: the quotes are wrong.") == 0   # nothing delivered yet
    path = runs_path(p.sandbox.root.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"run_id": "run_1", "kind": "team", "goal": "write the article"}) + "\n")
    assert p.learn_from_correction("Thanks, now add a dashboard.") == 0                         # not a correction
    n = p.learn_from_correction("Please revise the article: the quotes are wrong.")
    assert n == len(p.registry.ids())
    for agent_id in p.registry.ids():
        assert any(r.metadata.get("human_feedback") == "revision" for r in p.registry.get(agent_id).memory.all())


def test_recalled_lessons_are_reported_with_their_origin(settings):
    def script(messages, tools):
        if tools is None and "planner" in messages[0]["content"]:
            return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"write notes for the team",'
                                       '"assignee":"writer"}]}')
        return _script(messages, tools)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    writer = p.registry.get("writer")
    writer.memory.add(MemoryRecord(agent_id="writer", task_goal="write notes for the team", success=False,
                                   summary="s", lesson="Write notes as bullet points, not prose.",
                                   metadata={"team": "other_team", "chat": "chat_x", "run_id": "run_0"}))
    p.controller.run_goal("write notes for the team")
    events = [m for m in p.bus.history(DEFAULT_GROUP) if (m.metadata or {}).get("event") == "lessons_recalled"]
    assert events, "the agent should announce the lessons it recalled"
    item = events[0].metadata["lessons"][0]
    assert item["team"] == "other_team" and item["from_failure"] and not item["same_chat"]
