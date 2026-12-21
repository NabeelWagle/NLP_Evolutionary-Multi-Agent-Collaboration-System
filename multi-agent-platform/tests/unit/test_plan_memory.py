"""The planner reads the coordinator's saved lessons (offline, mock LLM)."""
from mas_platform.app import build_platform
from mas_platform.llm import LLMResponse, MockLLMClient
from mas_platform.memory import JsonMemoryStore, MemoryRecord, record_human_feedback, retrieve_for_planning

FEEDBACK = "Nobody checks the final file: add a final check by someone who did not write it."


class PlanSpy:
    """Keeps every planning prompt; the plan is always one step."""

    def __init__(self):
        self.prompts = []

    def __call__(self, messages, tools):
        text = messages[0]["content"]
        if tools is None and text.startswith("You are the planner"):
            self.prompts.append(text)
            return LLMResponse(content='{"subtasks": [{"id": "s1", "goal": "do it", "assignee": "manager"}]}')
        return LLMResponse(content='{"summary": "s", "lesson": "", "tags": []}' if tools is None else "done")


def platform(settings, memory=True):
    settings.memory.enabled = memory
    spy = PlanSpy()
    p = build_platform(settings=settings, llm=MockLLMClient(spy), human_mode="auto_approve")
    store = p.registry.get(p.controller.manager_id).memory
    record_human_feedback([store], FEEDBACK, "an unrelated newsroom article", "plan", {"run_id": "run_old"})
    return p, spy, store


def test_planner_sees_feedback_on_an_earlier_plan_and_the_chat_shows_it(settings):
    p, spy, store = platform(settings)
    assert p.controller.run_goal("Build a lending tracker with Python").success
    assert FEEDBACK in spy.prompts[0]
    shown = [m for m in p.bus.history("group:main") if m.metadata.get("purpose") == "for the plan"]
    assert len(shown) == 1 and "from memory for the plan" in shown[0].content
    assert [r.uses for r in store.all() if FEEDBACK in r.lesson] == [1]


def test_planner_sees_no_lessons_when_memory_is_off(settings):
    p, spy, store = platform(settings, memory=False)
    p.controller.run_goal("Build a lending tracker with Python")
    assert spy.prompts and all(FEEDBACK not in x and "Lessons from earlier work" not in x for x in spy.prompts)
    assert [r.uses for r in store.all()] == [0]


def test_plan_feedback_comes_first_and_the_total_is_capped(tmp_path):
    store = JsonMemoryStore("lead", tmp_path / "m.jsonl")
    assert retrieve_for_planning(store, "anything") == []
    for w in ("alpha", "bravo", "delta", "gamma", "omega", "sigma"):
        store.add(MemoryRecord(agent_id="lead", task_goal=f"lending tracker {w}", success=True, summary="s",
                               lesson=f"{w} lending tracker advice {w}one {w}two {w}three"))
    record_human_feedback([store], FEEDBACK, "zzz", "plan")
    got = retrieve_for_planning(store, "lending tracker", k=5)
    assert len(got) == 5 and got[0].metadata["human_feedback"] == "plan"
    assert len({r.id for r in got}) == 5
