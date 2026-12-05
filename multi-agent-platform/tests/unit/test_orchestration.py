"""Orchestration + HITL tests (LIU Jiayu). Offline, MockLLMClient."""
import json
import threading
import time

from conftest import call
from mas_platform.app import build_platform
from mas_platform.human.approvals import AutoHuman
from mas_platform.llm import LLMResponse, MockLLMClient
from mas_platform.orchestration.planner import Planner
from mas_platform.core.schemas import Plan, SubtaskPlan


def test_bidding_gives_each_subtask_to_best_bidder(settings):
    def script(messages, tools):
        prompt = messages[0]["content"]
        if "You are coder" in prompt:
            return LLMResponse(content='{"bids": [{"id": "s1", "score": 9, "reason": "code"}, {"id": "s2", "score": 2}]}')
        if "You are writer" in prompt:
            return LLMResponse(content='{"bids": [{"id": "s1", "score": 3}, {"id": "s2", "score": 8, "reason": "docs"}]}')
        return LLMResponse(content='{"bids": []}')
    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    plan = Plan(goal="g", subtasks=[SubtaskPlan(id="s1", goal="write code", assignee="writer"),
                                     SubtaskPlan(id="s2", goal="write doc", assignee="manager")])
    posted = []
    out = p.controller.planner.negotiate(plan, {a.id: a.spec for a in p.registry.all()},
                                         post=lambda s, t: posted.append((s, t)))
    assert [s.assignee for s in out.subtasks] == ["coder", "writer"]
    assert any("My bids" in t for _, t in posted) and any("s1 → @coder" in t for _, t in posted)


def test_parallel_wave_runs_concurrently(settings):
    plan = ('{"subtasks":[{"id":"s1","goal":"A","assignee":"coder","depends_on":[]},'
            '{"id":"s2","goal":"B","assignee":"writer","depends_on":[]}],"needs_clarification":null}')
    active, peak, lock = [0], [0], threading.Lock()

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                return LLMResponse(content=plan)
            if "wants to assign you" in first:
                return LLMResponse(content='{"accept": true}')
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}' if "reviewing" in first else "FINAL")
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.2)
        with lock:
            active[0] -= 1
        return call("finish", answer="done", success=True)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    report = p.controller.run_goal("do A and B")
    assert report.success and report.subtasks_succeeded == 2
    assert peak[0] == 2  # both sub-tasks ran at the same time


def test_retry_then_success(settings):
    attempts = []

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"X","assignee":"coder"}]}')
            return LLMResponse(content='{"summary":"","lesson":"retry helps","tags":[]}')
        attempts.append(1)
        ok = len(attempts) > 1
        return call("finish", answer="ok" if ok else "", success=ok)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    report = p.controller.run_goal("x")
    assert report.success and report.retries == 1


def test_router_llm_picks_single_agent(settings):
    llm = MockLLMClient(lambda m, t: LLMResponse(content='{"route": "coder", "reason": "code"}'))
    p = build_platform(settings=settings, llm=llm, human_mode="auto_approve")
    assert p.router.route("print hello in python") == ("coder", "print hello in python")
    assert p.router.route("@writer hi") == ("writer", "hi")


def test_critical_tool_from_config_needs_approval(settings):
    settings.human.critical_tools = ["write_file"]
    human_denies = AutoHuman(approve_all=False)

    def script(messages, tools):
        if tools is None:
            return LLMResponse(content="{}")
        if not any(m["role"] == "tool" for m in messages):
            return call("write_file", path="a.md", content="x")
        return call("finish", answer=messages[-1]["content"], success=False)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    for a in p.registry.all():
        a.human = human_denies
    from mas_platform.core.schemas import Task
    out = p.registry.get("writer").run_task(Task(goal="write"))
    assert "denied" in out.answer and human_denies.decisions[0]["approved"] is False


def test_step_limit_warns_then_retry_continues_from_progress(settings):
    """5 steps before the limit the agent is warned; at the limit it writes a progress note, and the
    retry gets that note instead of starting over."""
    settings.runtime.max_agent_steps = 8
    seen = {"warned_at": None, "retry_ctx": ""}

    def script(messages, tools):
        first, last = messages[0]["content"], messages[-1]["content"] or ""
        if tools is None:
            if "planner" in first:
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"X","assignee":"coder"}]}')
            if "ran out of steps" in last:
                return LLMResponse(content="- found A\n- saved notes.md\n- left: B")
            return LLMResponse(content='{"summary":"","lesson":"save progress early","tags":[]}')
        if "ran out of steps" in messages[1]["content"]:          # the retry
            seen["retry_ctx"] = messages[1]["content"]
            return call("finish", answer="done B", success=True)
        if "steps left" in last and seen["warned_at"] is None:
            seen["warned_at"] = sum(1 for m in messages if m["role"] == "assistant") + 1
        return call("list_files")                                  # never finishes on the first attempt

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    report = p.controller.run_goal("x")
    assert seen["warned_at"] == 4                                  # step 4 of 8: 5 steps left
    assert "found A" in seen["retry_ctx"] and "don't redo" in seen["retry_ctx"]
    assert report.success and report.retries == 1
    texts = [m.content for m in p.bus.history("group:main")]
    assert any("FAILED: Step limit (8)" in t and "found A" in t for t in texts)


def test_api_outage_is_reported_not_hidden_behind_a_one_step_plan(settings):
    """If the AI service is down, the run fails with a clear message instead of a fake one-step plan."""
    from mas_platform.llm import LLMError

    def script(messages, tools):
        raise LLMError("LLM call failed after 3 attempts: HTTP 502")

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    report = p.controller.run_goal("build something")
    assert not report.success and report.subtasks_total == 0
    assert "not responding" in report.error and "502" in report.error
    assert not any("start this plan" in m.content for m in p.bus.history("group:main"))


def test_empty_progress_note_falls_back_to_files_and_last_actions(settings):
    """If the model returns nothing for the progress note, the retry still gets files + last actions."""
    settings.runtime.max_agent_steps = 6
    from mas_platform.core.schemas import Task

    def script(messages, tools):
        if tools is None:
            if "ran out of steps" in (messages[-1]["content"] or ""):
                return LLMResponse(content="")                       # empty note (thinking used the budget)
            return LLMResponse(content='{"summary":"","lesson":"l","tags":[]}')
        return call("write_file", path="draft.md", content="first version")

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    out = p.registry.get("writer").run_task(Task(goal="write a long report"))
    assert not out.success and "Step limit (6)" in out.error
    assert "draft.md" in out.answer and "write_file" in out.answer


def test_answers_to_planner_questions_reach_every_subtask_and_the_final_answer(settings):
    """The human's answers before planning are given to the agents doing the work, not only the planner."""
    from mas_platform.human.approvals import AutoHuman
    seen = {"subtask": "", "synth": ""}
    first_plan = {"done": False}

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                if not first_plan["done"]:
                    first_plan["done"] = True
                    return LLMResponse(content='{"needs_clarification": "Which branches?", "subtasks": []}')
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"make data","assignee":"coder"},'
                                           '{"id":"s2","goal":"write report","assignee":"writer"}]}')
            if "final answer for the human" in first:
                seen["synth"] = first
                return LLMResponse(content="FINAL")
            return LLMResponse(content='{"summary":"","lesson":"l","tags":[]}')
        seen["subtask"] = messages[1]["content"]
        return call("finish", answer="ok", success=True)

    settings.orchestration.negotiate = False
    p = build_platform(settings=settings, llm=MockLLMClient(script), human=AutoHuman(default_answer="Mong Kok and Sha Tin"))
    report = p.controller.run_goal("analyse my shop")
    assert report.success
    assert "Mong Kok and Sha Tin" in seen["subtask"] and "Which branches?" in seen["subtask"]
    assert "Mong Kok and Sha Tin" in seen["synth"]


def test_every_subtask_sees_the_full_original_request(settings):
    """In-class test 9: the mock materials sat at the end of a long request; the reporter's sub-task only had
    the planner's one-line goal and a chat history cut to 600 characters, so it had to ask for them."""
    materials = "[MOCK 1] Ceramic mug: making it 2.0 kg CO2e, each wash 0.02 kg CO2e."
    request = "Check this headline for students. " + "Background. " * 120 + materials + " Use only these."
    seen = []

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"build an evidence brief","assignee":"researcher"},'
                                           '{"id":"s2","goal":"write the article","assignee":"writer","depends_on":["s1"]}]}')
            if "final answer for the human" in first:
                return LLMResponse(content="FINAL")
            return LLMResponse(content='{"summary":"","lesson":"l","tags":[]}')
        if not any(m["role"] == "tool" for m in messages):
            seen.append(messages[1]["content"])
        return call("finish", answer="ok", success=True)

    settings.orchestration.negotiate = False
    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    assert p.controller.run_goal(request).success
    assert len(seen) == 2 and all(materials in s and "original request" in s for s in seen)


def test_request_block_is_bounded():
    from mas_platform.orchestration.controller import MAX_REQUEST_CHARS, _request_block
    block = _request_block("x" * (MAX_REQUEST_CHARS + 500))
    assert block.count("x") == MAX_REQUEST_CHARS and "[truncated]" in block
