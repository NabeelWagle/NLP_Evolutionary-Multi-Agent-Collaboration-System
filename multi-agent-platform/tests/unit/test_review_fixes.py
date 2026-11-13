"""Plan sign-off is not a tool approval; bids run concurrently; HITL prompts stay in their channel."""
import threading
import time

from conftest import call
from mas_platform.app import build_platform
from mas_platform.core.schemas import Plan, SubtaskPlan
from mas_platform.evaluation.checks import CheckContext, check_approval_requested
from mas_platform.llm import LLMResponse, MockLLMClient


def test_plan_sign_off_does_not_count_as_tool_approval():
    ctx = CheckContext(platform=None, report=None, approvals=[("manager", "start this plan?\nPlan: ...")])
    assert check_approval_requested({}, ctx)[0] is False
    ctx.approvals.append(("coder", "DELETE file 'tmp.txt'"))
    assert check_approval_requested({}, ctx)[0] is True


def test_bids_are_requested_concurrently(settings):
    active, peak, lock = [0], [0], threading.Lock()

    def script(messages, tools):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.2)
        with lock:
            active[0] -= 1
        return LLMResponse(content='{"bids": []}')

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    plan = Plan(goal="g", subtasks=[SubtaskPlan(id="s1", goal="a", assignee="coder"),
                                     SubtaskPlan(id="s2", goal="b", assignee="writer")])
    p.controller.planner.negotiate(plan, {a.id: a.spec for a in p.registry.all()})
    assert peak[0] > 1


def test_dm_approval_is_asked_in_the_dm(settings):
    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        if any(m["role"] == "tool" for m in messages):
            return call("finish", answer="deleted", success=True)
        return call("delete_file", path="tmp.txt")

    settings.human.clarify_direct = False
    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    (p.sandbox.workspace("coder") / "tmp.txt").write_text("x")
    p.registry.get("coder").chat("delete tmp.txt")
    requests = [m for m in p.bus.history("dm:coder") if m.kind.value == "approval_request"]
    assert requests and not [m for m in p.bus.history("group:main") if m.kind.value == "approval_request"]
