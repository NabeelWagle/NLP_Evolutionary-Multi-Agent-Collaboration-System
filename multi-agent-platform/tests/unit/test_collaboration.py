"""2.1 Communication & collaboration: chat memory, persistent history, routing, HITL (offline)."""
from conftest import call
from mas_platform.app import build_platform
from mas_platform.core.events import MessageBus
from mas_platform.core.schemas import MessageKind
from mas_platform.human.approvals import AutoHuman
from mas_platform.llm import LLMResponse, MockLLMClient


def test_chat_history_survives_restart(tmp_path):
    log = tmp_path / "messages.jsonl"
    bus = MessageBus(log_path=log)
    bus.post("dm:coder", "human", "my name is Alex")
    bus.post("dm:coder", "coder", "nice to meet you", kind=MessageKind.TASK_RESULT)
    bus.post("dm:coder", "coder", "Starting: x", kind=MessageKind.SYSTEM)
    again = MessageBus(log_path=log)                      # new process
    text = again.transcript("dm:coder")
    assert "my name is Alex" in text and "nice to meet you" in text and "Starting" not in text


def test_dm_followup_sees_history(settings):
    seen = []

    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        seen.append(messages[1]["content"])
        return call("finish", answer="done", success=True)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    coder = p.registry.get("coder")
    coder.chat("write hello.py")
    coder.chat("now add a test")
    assert "write hello.py" in seen[-1]                   # 2nd turn knows the 1st


def test_group_small_talk_goes_to_one_agent(settings):
    def script(messages, tools):
        if tools is None:
            if "route messages" in messages[0]["content"]:
                return LLMResponse(content='{"route": "manager", "reason": "greeting"}')
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        return call("finish", answer="Hello!", success=True)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    out = p.handle_group_message("hi there")
    assert out.agent_id == "manager" and out.answer == "Hello!"


def test_direct_request_asks_human_when_ambiguous(settings):
    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "A human sent you this request" in first:
                return LLMResponse(content='{"ask": true, "question": "What is your friend called?"}')
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        return call("finish", answer=messages[1]["content"], success=True)

    p = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    p.human.answers = {"friend": "Sam"}
    out = p.handle_group_message("@writer write a poem for my friend please")
    assert p.human.questions_asked and "Sam" in out.answer


def test_rejected_plan_is_replanned_with_feedback(settings):
    plans = []

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                plans.append(first)
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"X","assignee":"writer"}]}')
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        return call("finish", answer="ok", success=True)

    human = RejectFirstPlan(default_answer="use bullet points")
    p = build_platform(settings=settings, llm=MockLLMClient(script), human=human)
    report = p.controller.run_goal("write notes")
    assert len(plans) == 2 and "use bullet points" in plans[1] and report.success
    # the revised plan is shown to the human again before anything runs
    assert sum(a.startswith("start this plan?") for _, a in human.approvals_requested) == 2


def test_plan_never_approved_does_not_run(settings):
    ran = []

    def script(messages, tools):
        first = messages[0]["content"]
        if tools is None:
            if "planner" in first:
                return LLMResponse(content='{"subtasks":[{"id":"s1","goal":"X","assignee":"writer"}]}')
            return LLMResponse(content='{"summary":"","lesson":"ok","tags":[]}')
        ran.append(1)
        return call("finish", answer="ok", success=True)

    human = AutoHuman(approve_all=False, default_answer="no")
    p = build_platform(settings=settings, llm=MockLLMClient(script), human=human)
    report = p.controller.run_goal("write notes")
    assert not report.success and not ran
    assert not report.crashed and "did not approve" in report.error   # the human's choice, not a crash
    assert len(human.approvals_requested) == p.controller.max_plan_revisions
    # feedback is asked only between versions, not after the last denial (no plan nobody will see)
    feedback = [q for _, q in human.questions_asked if "change in the plan" in q]
    assert len(feedback) == p.controller.max_plan_revisions - 1


class RejectFirstPlan(AutoHuman):
    """Rejects the first plan, approves everything after that."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.rejected = False

    def approve(self, agent_id, action, channel=None):
        super().approve(agent_id, action)
        if action.startswith("start this plan?") and not self.rejected:
            self.rejected = True
            return False
        return True
