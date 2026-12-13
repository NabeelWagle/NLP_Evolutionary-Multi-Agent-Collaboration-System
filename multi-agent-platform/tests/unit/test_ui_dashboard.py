"""Dashboard regressions: live data, historical provenance, filters and UI callbacks."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import call
from mas_platform.app import build_platform
from mas_platform.core.runlog import append_run, runs_path
from mas_platform.core.schemas import MessageKind, Plan, SubtaskPlan, Task, TaskStatus
from mas_platform.llm import LLMResponse, MockLLMClient
from mas_platform.memory import MemoryRecord
from mas_platform.orchestration.task_store import TaskStore
from mas_platform.ui import dashboard


@pytest.fixture
def platform(settings):
    return build_platform(settings=settings, llm=MockLLMClient(), human_mode="auto_approve")


def seeded_tasks(platform):
    store = TaskStore("run_test", platform.controller.checkpoint_dir)
    root = store.add(Task(goal="Review <script>unsafe</script>", status=TaskStatus.RUNNING, started_at=100))
    tasks = platform.controller._create_tasks([
        SubtaskPlan(id="s1", goal="Inspect", assignee="researcher"),
        SubtaskPlan(id="s2", goal="Verify", assignee="coder", depends_on=["s1"]),
        SubtaskPlan(id="s3", goal="Report", assignee="writer", depends_on=["s1", "s2"]),
    ], root, store)
    tasks[0].status = TaskStatus.SUCCEEDED
    tasks[0].started_at, tasks[0].finished_at = 100, 124
    tasks[1].status, tasks[1].started_at = TaskStatus.RUNNING, 124
    tasks[1].metadata["attempts"] = 2
    store.update(tasks[0])
    store.update(tasks[1])
    platform.controller.current_store = store
    return store, tasks


def test_live_progress_dependencies_retry_wait_and_restart(platform):
    store, tasks = seeded_tasks(platform)
    active = {"started": 99, "goal": "Review", "channel": "group:main"}
    run = dashboard.resolve(dashboard.catalog(platform, active), "latest")
    pending = {"task_id": tasks[1].id, "text": "Confirm?", "agent": "coder"}
    summary, rows, snapshot = dashboard.progress_data(platform, run, pending, now=155)
    assert "1 / 3 succeeded" in summary and "<script>" not in summary
    assert rows[1][1:] == ["coder", "Waiting for you", "s1", "31s", "1"]
    assert rows[2][3] == "s1, s2"
    snapshot[1]["metadata"]["attempts"] = 99
    assert store.get(tasks[1].id).metadata["attempts"] == 2
    # No worker survived a restart; do not present an old RUNNING checkpoint as live work.
    platform.controller.current_store = None
    recovered = dashboard.resolve(dashboard.catalog(platform), "latest")
    _, recovered_rows, _ = dashboard.progress_data(platform, recovered, now=155)
    assert recovered_rows[1][2] == recovered_rows[2][2] == "Interrupted"
    assert dashboard.checkpoint(platform, "../outside") == {}


def test_direct_request_has_live_progress_and_persisted_tool_log(platform):
    tid = "t_direct"
    platform.bus.post("group:main", "coder", "Starting: Write a file", kind=MessageKind.SYSTEM, task_id=tid,
                      metadata={"event": "task_started", "run_id": tid, "goal": "Write a file"})
    platform.bus.post("group:main", "coder", "write_file OK", kind=MessageKind.SYSTEM, task_id=tid,
                      metadata={"event": "tool_finished", "tool": "write_file", "ok": True,
                                "run_id": tid, "duration_s": 0.2})
    platform.bus.post("group:main", "writer", "Starting: Check output", kind=MessageKind.SYSTEM,
                      task_id="t_child", metadata={"event": "task_started", "run_id": tid,
                                                 "parent_id": tid, "delegated": True})
    platform.bus.post("group:main", "writer", "checked", kind=MessageKind.TASK_RESULT,
                      task_id="t_child", metadata={"success": True, "run_id": tid})
    platform.bus.post("group:main", "coder", "done", kind=MessageKind.TASK_RESULT, task_id=tid,
                      metadata={"success": True, "run_id": tid})
    run = {"run_id": tid, "goal": "Write a file", "started": 0, "success": True}
    _, rows, tasks = dashboard.progress_data(platform, run)
    assert rows[0][2] == "Succeeded"
    assert rows[1][3] == "Delegated from t_direct" and rows[1][2] == "Succeeded"
    _, logs = dashboard.task_details(platform, run, tasks, tid)
    assert "write_file · OK · 0.20s" in logs


def test_run_metrics_filter_preserves_dm_and_incomplete_semantics(platform):
    path = runs_path(platform.settings.runtime_path)
    append_run(path, {"run_id": "R1", "kind": "team", "goal": "First", "success": True,
                      "duration_s": 90, "agent_time_s": 70, "human_wait_s": 20,
                      "tokens": 8400, "llm_calls": 10, "started": 100})
    append_run(path, {"run_id": "R2", "kind": "team", "goal": "Second", "success": False,
                      "duration_s": 120, "agent_time_s": 90, "human_wait_s": 30,
                      "tokens": 12600, "llm_calls": 14, "started": 200})
    append_run(path, {"run_id": "DM", "kind": "dm", "goal": "Chat", "success": True,
                      "duration_s": 5, "tokens": 100, "started": 300})
    runs = dashboard.catalog(platform)
    overview, rows = dashboard.results_view(platform, runs)
    assert "50.0%" in overview and "210s" in overview and "21,100" in overview
    assert len(rows) == 3
    first, rows = dashboard.results_view(platform, runs, "R1")
    assert "100.0%" in first and "90s" in first and "8,400" in first and len(rows) == 1
    live = {"run_id": "__active__", "incomplete": True, "live": True, "status": "Running"}
    live_view, _ = dashboard.results_view(platform, [live])
    assert "0.0%" not in live_view and "completed records only" in live_view


def test_memory_sources_survive_deduplication_and_old_checkpoints(platform):
    _, tasks = seeded_tasks(platform)
    memory = platform.registry.get("coder").memory
    def record(run_id, task_id):
        return MemoryRecord(agent_id="coder", task_goal="Write tests", success=True,
                            summary="", lesson="Always run pytest after writing tests",
                            metadata={"task_id": task_id, "run_id": run_id,
                                      "sources": [{"task_id": task_id, "run_id": run_id}]})
    memory.add(record("R1", "a"))
    memory.add(record("R2", "b"))
    assert len(memory.all()) == 1
    assert dashboard.source_runs(memory.all()[0], {}) == {"R1", "R2"}
    memory.add(MemoryRecord(agent_id="coder", task_goal="Legacy known", success=False,
                           summary="", lesson="Inspect the dependency file before proceeding",
                           metadata={"task_id": tasks[1].id}))
    memory.add(MemoryRecord(agent_id="coder", task_goal="Legacy unknown", success=True,
                           summary="", lesson="<img src=x onerror=alert(1)>"))
    assert "Always run pytest" in dashboard.memory_view(platform, "R1", "coder")
    assert "Always run pytest" in dashboard.memory_view(platform, "R2", "coder")
    assert "Inspect the dependency" in dashboard.memory_view(platform, "run_test", "coder")
    assert "Legacy unknown" not in dashboard.memory_view(platform, "run_test")
    all_memories = dashboard.memory_view(platform)
    assert "Unknown (legacy memory)" in all_memories and "<img" not in all_memories
    assert "No lessons" in dashboard.memory_view(platform, "R1", "writer")


def test_agent_records_real_run_provenance_and_tool_events(platform):
    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"done","lesson":"Always verify the saved output","tags":[]}')
        if not any(m["role"] == "tool" for m in messages):
            return call("write_file", path="report.md", content="done")
        return call("finish", answer="done", success=True)
    agent = platform.registry.get("coder")
    agent.llm = MockLLMClient(script)
    outcome = agent.run_task(Task(goal="Write a report", assignee="coder", metadata={"run_id": "R1"}))
    assert outcome.success
    record = agent.memory.all()[0]
    assert record.metadata["run_id"] == "R1"
    assert record.metadata["sources"][0]["task_id"] == outcome.task_id
    events = dashboard.read_messages(platform)
    assert any(m.get("metadata", {}).get("event") == "tool_started" for m in events)
    assert any(m.get("metadata", {}).get("event") == "tool_finished" for m in events)


def test_delegated_work_keeps_run_memory_and_nested_progress(platform, monkeypatch):
    from mas_platform.core.runlog import active_task
    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"done","lesson":"Verify delegated results before final delivery","tags":[]}')
        if "Inner task" in messages[1]["content"]:
            return call("finish", answer="inner completed", success=True)
        if any(m["role"] == "tool" for m in messages):
            return call("finish", answer="outer completed", success=True)
        return call("delegate", agent_id="coder", task="Inner task")
    # All agents and the controller share this real client interface.
    llm = MockLLMClient(script)
    platform.controller.llm = llm
    for agent in platform.registry.all():
        agent.llm = llm
    platform.controller.negotiate = False
    platform.controller.approve_plans = False
    monkeypatch.setattr(platform.controller.planner, "plan", lambda *args, **kwargs:
                        Plan(goal="Outer", subtasks=[SubtaskPlan(id="s1", goal="Outer", assignee="manager")]))
    report = platform.controller.run_goal("Outer")
    assert report.success and report.subtasks_total == 1
    tasks = platform.controller.current_store.snapshot()
    nested = next(t for t in tasks.values() if t["metadata"].get("delegated"))
    assert nested["metadata"]["run_id"] == report.run_id
    assert nested["parent_id"] in tasks and nested["status"] == "succeeded"
    record = platform.registry.get("coder").memory.all()[0]
    assert dashboard.source_runs(record, {}) == {report.run_id}
    run = dashboard.resolve(dashboard.catalog(platform), report.run_id)
    _, rows, _ = dashboard.progress_data(platform, run)
    assert any(row[3] == "Delegated from s1" for row in rows)
    assert active_task.get() is None


def test_web_submission_claim_and_human_task_context():
    pytest.importorskip("gradio")
    from mas_platform.ui.web import TeamSessions, WebHuman
    sessions = TeamSessions(build=lambda **kwargs: None)
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: sessions.try_start("general", "goal", "group:main"), range(20)))
    assert sum(claims) == 1
    sessions.finish("general")
    assert sessions.try_start("general", "next", "group:main")
    human = WebHuman(timeout_s=2)
    entered = threading.Event()
    def ask():
        with human.task_context("t_wait"):
            entered.set()
            return human.ask("coder", "Confirm?")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(ask)
        assert entered.wait(1)
        # Wait for the request itself, rather than assuming thread scheduling order.
        import time
        deadline = time.monotonic() + 1
        while human.pending is None and time.monotonic() < deadline:
            time.sleep(0.001)
        pending = human.pending
        assert pending["task_id"] == "t_wait"
        assert not human.respond("wrong", "stale-id")
        assert human.respond("yes", pending["id"])
        assert future.result(timeout=1) == "yes"


def test_gradio_callbacks_use_live_data_and_reset_stale_selections(platform):
    pytest.importorskip("gradio")
    from mas_platform.ui.web import TeamSessions, build_ui
    seeded_tasks(platform)
    sessions = TeamSessions(build=lambda **kwargs: (platform))
    assert sessions.try_start("general", "Review", "group:main")
    # Use an earlier request time because the fixture's checkpoint uses deterministic timestamps.
    sessions.active["general"]["started"] = 99
    demo = build_ui(sessions)
    functions = {f.fn.__name__: f.fn for f in demo.fns.values() if f.fn}
    values = functions["progress_view"]("general", "latest", "stale-task")
    assert values[3]["value"] in values[6]
    assert len(values[2]) == 3
    result_values = functions["results_view"]("general", "stale-run", "stale-agent", None)
    assert result_values[0]["value"] == "all" and result_values[6]["value"] == "all"
    assert len(functions["refresh"]("general", "Group chat", -1)) == 10
    assert functions["poll_progress"]("general", "latest", None, "chat")[0]["__type__"] == "update"
    sessions.finish("general")
    demo.close()
