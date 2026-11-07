"""Central controller: human goal -> plan -> run sub-tasks (respecting dependencies) -> final answer.

Baseline: sequential execution in dependency order; results of dependencies are passed to
the next agent as context (and files are shared into its inbox). Manager writes the final answer.
TODO(Member 2 - LIU Jiayu): parallel execution of independent sub-tasks (ThreadPoolExecutor), retry /
re-plan on failure, negotiation step before execution, better final synthesis.
"""
from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field

from ..agents.registry import AgentRegistry
from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import AgentOutcome, MessageKind, Plan, Task, TaskStatus, new_id
from ..sandbox.manager import SandboxManager
from .planner import Planner
from .task_store import TaskStore


class RunReport(BaseModel):
    """Result of one top-level goal. The evaluation harness (Member 4 - GU Tianyang) consumes this."""
    run_id: str
    goal: str
    success: bool
    final_answer: str
    subtasks_total: int
    subtasks_succeeded: int
    duration_s: float
    tasks: list[dict[str, Any]] = Field(default_factory=list)
    plan: dict[str, Any] | None = None
    error: str | None = None


SYNTH_PROMPT = """The team finished working on the goal below. Write the final answer for the human.
Be concise and complete; mention any files produced (with paths) and anything that failed.

## Goal
{goal}

## Sub-task results
{results}"""


class Controller:
    def __init__(self, registry: AgentRegistry, planner: Planner, bus: MessageBus,
                 sandbox: SandboxManager, checkpoint_dir, llm: Any, manager_id: str, human=None,
                 settings: Any = None):
        self.registry = registry
        self.planner = planner
        self.bus = bus
        self.sandbox = sandbox
        self.checkpoint_dir = checkpoint_dir
        self.llm = llm
        self.manager_id = manager_id
        self.human = human
        self.settings = settings  # TODO(Member 2 - LIU Jiayu): negotiation / parallel / retry options

    # ------------------------------------------------------------------
    def delegate(self, from_agent: str, to_agent: str, goal: str, depth: int) -> AgentOutcome:
        """Called by Agent.delegate tool: one agent assigning work to another."""
        self.bus.post(DEFAULT_GROUP, from_agent, f"@{to_agent} {goal}", kind=MessageKind.TASK_ASSIGN)
        task = Task(goal=goal, assignee=to_agent, created_by=from_agent)
        return self.registry.get(to_agent).run_task(task, depth=depth)

    # ------------------------------------------------------------------
    def run_goal(self, goal: str, channel: str = DEFAULT_GROUP) -> RunReport:
        t0 = time.time()
        run_id = new_id("run_")
        store = TaskStore(run_id, self.checkpoint_dir)
        root = store.add(Task(goal=goal, created_by="human", status=TaskStatus.RUNNING, started_at=t0))
        self.bus.post(channel, "human", goal, kind=MessageKind.TASK_ASSIGN, task_id=root.id)

        try:
            plan = self.planner.plan(goal)
            if plan.needs_clarification and self.human is not None:
                answer = self.human.ask(self.manager_id, plan.needs_clarification, channel)
                plan = self.planner.plan(goal, extra_context=f"Q: {plan.needs_clarification}\nA: {answer}")
            self.bus.post(channel, self.manager_id, self._plan_text(plan), kind=MessageKind.SYSTEM, task_id=root.id)

            local_to_task: dict[str, Task] = {}
            for s in plan.subtasks:
                local_to_task[s.id] = store.add(Task(goal=s.goal, parent_id=root.id, assignee=s.assignee,
                                                     created_by=self.manager_id, metadata={"local_id": s.id}))
            for s in plan.subtasks:  # map local dependency ids -> real task ids
                local_to_task[s.id].depends_on = [local_to_task[d].id for d in s.depends_on if d in local_to_task]

            for task in self._topological(list(local_to_task.values())):
                self._run_subtask(task, store, channel)

            subtasks = store.children(root.id)
            ok = [t for t in subtasks if t.status == TaskStatus.SUCCEEDED]
            final = self._synthesize(goal, subtasks)
            root.status = TaskStatus.SUCCEEDED if len(ok) == len(subtasks) else TaskStatus.FAILED
            root.result = final
        except Exception as e:  # anything unexpected -> failed run, never a crash
            plan, subtasks, ok, final = None, store.children(root.id), [], ""
            root.status, root.error = TaskStatus.FAILED, f"{type(e).__name__}: {e}"

        root.finished_at = time.time()
        store.update(root)
        self.bus.post(channel, self.manager_id, final or f"Run failed: {root.error}",
                      kind=MessageKind.TASK_RESULT, task_id=root.id)
        return RunReport(
            run_id=run_id, goal=goal, success=root.status == TaskStatus.SUCCEEDED, final_answer=final,
            subtasks_total=len(subtasks), subtasks_succeeded=len(ok), duration_s=root.finished_at - t0,
            tasks=[t.model_dump(mode="json") for t in store.tasks.values()],
            plan=plan.model_dump() if plan else None, error=root.error,
        )

    # ------------------------------------------------------------------
    def _run_subtask(self, task: Task, store: TaskStore, channel: str) -> None:
        deps = [store.get(d) for d in task.depends_on]
        failed = [d for d in deps if d.status != TaskStatus.SUCCEEDED]
        if failed:
            task.status, task.error = TaskStatus.FAILED, f"Dependency failed: {[d.id for d in failed]}"
            store.update(task)
            return
        context_parts = []
        for d in deps:  # pass results + share produced files into the assignee's inbox
            shared = []
            for art in d.artifacts:
                try:
                    rel = str(self._rel_to_workspace(d.assignee, art))
                    shared.append(str(self.sandbox.share(d.assignee, rel, task.assignee).name))
                except Exception:
                    continue
            files = f" (files in inbox/{d.assignee}/: {', '.join(shared)})" if shared else ""
            context_parts.append(f"### Result from {d.assignee} for '{d.goal[:80]}'{files}\n{d.result}")

        task.status, task.started_at = TaskStatus.RUNNING, time.time()
        store.update(task)
        self.bus.post(channel, self.manager_id, f"@{task.assignee} {task.goal}", kind=MessageKind.TASK_ASSIGN, task_id=task.id)
        out = self.registry.get(task.assignee).run_task(task, context="\n\n".join(context_parts), channel=channel)
        task.finished_at = time.time()
        task.status = TaskStatus.SUCCEEDED if out.success else TaskStatus.FAILED
        task.result, task.error = out.answer, out.error
        task.artifacts = sorted(self._artifacts_from_log(task))
        task.metadata.update({"steps": out.steps, "tool_calls": out.tool_calls})
        store.update(task)

    def _artifacts_from_log(self, task: Task) -> set[str]:
        agent = self.registry.get(task.assignee)
        return {a for entry in agent.gateway.call_log if entry.get("task") == task.id and entry.get("ok")
                for a in entry.get("artifacts", [])}

    def _rel_to_workspace(self, agent_id: str, path: str):
        from pathlib import Path
        return Path(path).resolve().relative_to(self.sandbox.workspace(agent_id).resolve())

    def _synthesize(self, goal: str, subtasks: list[Task]) -> str:
        if len(subtasks) == 1 and subtasks[0].result:
            return subtasks[0].result
        results = "\n\n".join(
            f"### [{t.status.value}] {t.assignee}: {t.goal}\n{t.result or t.error}" for t in subtasks)
        try:
            return self.llm.chat([{"role": "user", "content": SYNTH_PROMPT.format(goal=goal, results=results)}]).content
        except Exception:
            return results

    @staticmethod
    def _plan_text(plan: Plan) -> str:
        lines = ["Plan:"]
        for s in plan.subtasks:
            dep = f" (after {', '.join(s.depends_on)})" if s.depends_on else ""
            lines.append(f"  {s.id}. [{s.assignee}] {s.goal}{dep}")
        return "\n".join(lines)

    @staticmethod
    def _topological(tasks: list[Task]) -> list[Task]:
        by_id = {t.id: t for t in tasks}
        done: set[str] = set()
        order: list[Task] = []
        remaining = list(tasks)
        while remaining:
            ready = [t for t in remaining if all(d in done or d not in by_id for d in t.depends_on)]
            if not ready:  # cycle -> just run the rest in given order
                ready = remaining[:1]
            for t in ready:
                order.append(t)
                done.add(t.id)
                remaining.remove(t)
        return order
