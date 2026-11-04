"""Central controller: user task, optional decomposition, agent runs, final record."""

from __future__ import annotations

import time

from mas_platform.agents.registry import AgentRegistry
from mas_platform.core.events import EventLog, utc_now
from mas_platform.core.schemas import RunRecord, SubTask, SubTaskResult, TaskSpec, clip
from mas_platform.evaluation.checks import check_task
from mas_platform.evaluation.metrics import MetricsLog
from mas_platform.orchestration.planner import Planner
from mas_platform.orchestration.router import default_assignee, resolve_agent
from mas_platform.orchestration.task_store import TaskStore
from mas_platform.sandbox.artifacts import export_files, write_manifest


class Controller:
    def __init__(
        self,
        *,
        roster,
        registry: AgentRegistry,
        planner: Planner,
        events: EventLog,
        task_store: TaskStore,
        metrics: MetricsLog,
        runtime_dir,
        decompose: bool,
        verbose: bool = False,
    ) -> None:
        self.roster = roster
        self.registry = registry
        self.planner = planner
        self.events = events
        self.task_store = task_store
        self.metrics = metrics
        self.runtime_dir = runtime_dir
        self.decompose = decompose
        self.verbose = verbose

    def run_task(self, task: TaskSpec, *, channel: str = "group") -> RunRecord:
        started = time.perf_counter()
        started_at = utc_now()
        self.events.write(
            channel=channel,
            sender="human",
            kind="task",
            content=task.instruction,
            task_id=task.id,
        )
        results: list[SubTaskResult] = []
        fatal: str | None = None
        try:
            subtasks = self._subtasks(task)
            if self.verbose:
                print(f"[planner] {len(subtasks)} subtask(s)")
            prior: list[str] = []
            for subtask in subtasks:
                result = self._run_subtask(task, subtask, prior, channel)
                results.append(result)
                if result.output:
                    prior.append(f"{result.assignee}: {result.output}")
        except Exception as exc:
            fatal = f"{type(exc).__name__}: {exc}"

        sandboxes = {
            agent_id: runner.sandbox for agent_id, runner in self.registry.runners.items()
        }
        checks_ok, check_notes = check_task(task, sandboxes)
        goal = (
            fatal is None
            and bool(results)
            and all(item.success for item in results)
            and checks_ok
        )
        final_output = _render(results)
        if check_notes:
            final_output = f"{final_output}\n\n{check_notes}".strip()
        if fatal:
            final_output = f"{final_output}\n\nFatal error: {fatal}".strip()
        record = RunRecord(
            task_id=task.id,
            instruction=task.instruction,
            started_at=started_at,
            finished_at=utc_now(),
            elapsed_s=time.perf_counter() - started,
            goal_succeeded=goal,
            fatal_error=fatal,
            subtasks=results,
            final_output=final_output,
            check_notes=check_notes,
        )
        self.task_store.save(record)
        self.metrics.append(record)
        write_manifest(self.runtime_dir / "artifacts" / record.task_id, record)
        return record

    def run_direct(self, agent_id: str, instruction: str, task_id: str) -> RunRecord:
        """One human, one agent, no planner. This is the private channel."""

        spec = resolve_agent(agent_id, self.roster)
        task = TaskSpec(id=task_id, instruction=instruction)
        started = time.perf_counter()
        started_at = utc_now()
        channel = f"dm:{spec.id}"
        self.events.write(
            channel=channel,
            sender="human",
            kind="task",
            content=instruction,
            task_id=task.id,
        )
        subtask = SubTask(id="dm", assignee=spec.id, instruction=instruction)
        result = self._run_subtask(task, subtask, [], channel)
        record = RunRecord(
            task_id=task.id,
            instruction=instruction,
            started_at=started_at,
            finished_at=utc_now(),
            elapsed_s=time.perf_counter() - started,
            goal_succeeded=result.success,
            subtasks=[result],
            final_output=result.output,
        )
        self.task_store.save(record)
        self.metrics.append(record)
        write_manifest(self.runtime_dir / "artifacts" / record.task_id, record)
        return record

    def _subtasks(self, task: TaskSpec) -> list[SubTask]:
        if not self.decompose:
            return [
                SubTask(
                    id="s1",
                    assignee=default_assignee(self.roster),
                    instruction=task.instruction,
                )
            ]
        return self.planner.plan(task.instruction, self.roster)

    def _run_subtask(
        self,
        task: TaskSpec,
        subtask: SubTask,
        prior: list[str],
        channel: str,
    ) -> SubTaskResult:
        try:
            spec = resolve_agent(subtask.assignee, self.roster)
            runner = self.registry.get(spec.id)
            agent_run = runner.run(
                task_id=task.id,
                instruction=subtask.instruction,
                group_task=task.instruction,
                prior_notes=prior,
                channel=channel,
            )
            export_files(
                runner.sandbox,
                agent_run.created_files,
                self.runtime_dir / "artifacts" / task.id / spec.id,
            )
            return SubTaskResult(
                subtask_id=subtask.id,
                assignee=spec.id,
                success=agent_run.success,
                output=agent_run.output,
                created_files=agent_run.created_files,
                tools_used=agent_run.tools_used,
                questions=agent_run.questions,
                error=agent_run.error,
            )
        except Exception as exc:
            return SubTaskResult(
                subtask_id=subtask.id,
                assignee=subtask.assignee,
                success=False,
                output="",
                error=f"{type(exc).__name__}: {exc}",
            )


def _render(results: list[SubTaskResult]) -> str:
    if not results:
        return ""
    parts: list[str] = []
    for result in results:
        body = result.output if result.success else f"FAILED: {result.error or result.output}"
        parts.append(f"## {result.assignee} ({result.subtask_id})\n{clip(body, 4000)}")
    return "\n\n".join(parts)
