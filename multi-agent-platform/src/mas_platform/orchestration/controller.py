"""Central controller: human goal -> plan -> negotiate -> run sub-tasks -> recover -> final answer.

Pipeline:
  1. Planner.plan (asks the human first if the goal is too ambiguous)
  2. Planner.negotiate: assignees accept/decline, declined sub-tasks get reassigned
  3. Execute in dependency "waves"; independent sub-tasks of a wave run in parallel threads
     - results + produced files of dependencies are passed on (files shared into the inbox)
     - a failed sub-task is retried (orchestration.max_retries) with the error as context
  4. If something still failed: Planner.replan the remaining work once and run it
  5. Manager-side synthesis of the final answer -> RunReport (consumed by the evaluation harness)
"""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..agents.registry import AgentRegistry
from ..core.runlog import active_task, append_run, run_clock, runs_path, stop_clock
from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import AgentOutcome, MessageKind, Plan, SubtaskPlan, Task, TaskStatus, new_id
from ..llm import LLMError
from ..memory import format_lessons, retrieve_for_planning
from ..sandbox.manager import SandboxManager
from .planner import Planner
from .task_store import TaskStore


class PlanNotApproved(Exception):
    """The human rejected every version of the plan; the run stops without starting any work."""


class RunReport(BaseModel):
    """Result of one top-level goal. The evaluation harness (Member 4 - GU Tianyang) consumes this."""
    run_id: str
    goal: str
    success: bool
    crashed: bool = False
    final_answer: str
    subtasks_total: int
    subtasks_succeeded: int
    duration_s: float
    tasks: list[dict[str, Any]] = Field(default_factory=list)
    plan: dict[str, Any] | None = None
    error: str | None = None
    retries: int = 0
    replanned: bool = False


SYNTH_PROMPT = """The team finished working on the goal below. Write the final answer for the human.
Keep it short (at most ~6 lines): the outcome first, then the key facts/results, file paths produced,
and anything that failed. Don't repeat each sub-task step by step.

## Goal
{goal}

## Sub-task results
{results}"""


PLAN_LESSONS = """
Lessons from earlier work (yours and the human's feedback on your earlier plans). Apply the ones that fit this
goal; ignore details that belong to another task:
{lessons}"""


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
        self.learn_enabled = getattr(getattr(settings, "memory", None), "enabled", True)
        orch = getattr(settings, "orchestration", None)
        self.negotiate = getattr(orch, "negotiate", True)
        self.parallel = getattr(orch, "parallel", True)
        self.max_workers = getattr(orch, "max_workers", 3)
        self.max_retries = getattr(orch, "max_retries", 1)
        self.replan_on_failure = getattr(orch, "replan_on_failure", True)
        self.approve_plans = getattr(getattr(settings, "human", None), "approve_plans", False)
        self.max_plan_revisions = 3   # plan versions the human can reject before the run stops
        self.runs_file = runs_path(Path(checkpoint_dir).parent)   # metrics for every human request
        self.current_store: TaskStore | None = None

    # ------------------------------------------------------------------
    def delegate(self, from_agent: str, to_agent: str, goal: str, depth: int) -> AgentOutcome:
        """Called by Agent.delegate tool: one agent assigning work to another."""
        self.bus.post(DEFAULT_GROUP, from_agent, f"@{to_agent} {goal}", kind=MessageKind.TASK_ASSIGN)
        origin = active_task.get()
        task = Task(goal=goal, assignee=to_agent, created_by=from_agent,
                    parent_id=origin[1] if origin else None,
                    metadata={"run_id": origin[0], "delegated": True} if origin else {})
        store = self.current_store
        track = bool(origin and store and store.run_id == origin[0])
        task.status, task.started_at = TaskStatus.RUNNING, time.time()
        if track:
            store.add(task)
        try:
            outcome = self.registry.get(to_agent).run_task(task, depth=depth)
            task.status = TaskStatus.SUCCEEDED if outcome.success else TaskStatus.FAILED
            task.result, task.error = outcome.answer, outcome.error
            task.metadata["tool_calls"] = outcome.tool_calls
            task.artifacts = sorted(self._artifacts_from_log(task))
            return outcome
        except Exception as exc:
            task.status, task.error = TaskStatus.FAILED, f"{type(exc).__name__}: {exc}"
            raise
        finally:
            task.finished_at = time.time()
            if track:
                store.update(task)

    # ------------------------------------------------------------------
    def run_goal(self, goal: str, channel: str = DEFAULT_GROUP, context: str = "") -> RunReport:
        """`context` = recent conversation, so follow-up goals ("now add tests") make sense."""
        t0 = time.time()
        clock = run_clock(self.human, self.llm)
        run_id = new_id("run_")
        store = TaskStore(run_id, self.checkpoint_dir)
        root = store.add(Task(goal=goal, created_by="human", status=TaskStatus.RUNNING, started_at=t0))
        self.current_store = store
        self.bus.post(channel, "human", goal, kind=MessageKind.TASK_ASSIGN, task_id=root.id)
        plan: Plan | None = None
        replanned = False
        crashed = False
        final = ""
        plan_lessons: list = []

        try:
            self.sandbox.note_human_text(goal)   # e.g. "deliver it as HTML slides"
            extra = f"Recent conversation:\n{context}" if context else ""
            plan_lessons = self._recall_for_plan(goal, root, run_id, channel)
            if plan_lessons:
                extra += PLAN_LESSONS.format(lessons=format_lessons(plan_lessons))
            qa = ""   # the human's answers before planning: every sub-task and the final answer must see them
            plan = self.planner.plan(goal, extra_context=extra)
            if plan.needs_clarification and self.human is not None:
                answer = self.human.ask(self.manager_id, plan.needs_clarification, channel)
                qa = f"Q ({self.manager_id}): {plan.needs_clarification}\nA (human): {answer}"
                self.sandbox.note_human_text(answer)
                extra += "\n" + qa
                plan = self.planner.plan(goal, extra_context=extra)
            plan = self._negotiate(plan, channel, root.id)
            if self.approve_plans and self.human is not None:  # HITL: human signs off on every version of the plan
                for version in range(1, self.max_plan_revisions + 1):
                    if self.human.approve(self.manager_id, "start this plan?\n" + self._plan_text(plan), channel):
                        break
                    if version == self.max_plan_revisions:   # last version denied: stop, don't plan again
                        raise PlanNotApproved(f"the human did not approve the plan after {version} "
                                              "versions, so nothing was started")
                    feedback = self.human.ask(self.manager_id, "What should I change in the plan?", channel)
                    extra += f"\nThe human rejected the previous plan. Feedback: {feedback}"
                    qa += f"\nThe human's feedback on the plan: {feedback}"
                    self.sandbox.note_human_text(feedback)
                    self._learn_from_human(feedback, goal, run_id)
                    plan = self._negotiate(self.planner.plan(goal, extra_context=extra), channel, root.id)
            self.bus.post(channel, self.manager_id, self._plan_text(plan), kind=MessageKind.SYSTEM, task_id=root.id)
            self._context = "\n\n".join(p for p in (context, qa.strip()) if p)
            self._request = goal   # sub-tasks only get a one-line goal; the request may carry their materials

            self._execute(self._create_tasks(plan.subtasks, root, store), store, channel)

            failed = [t for t in store.children(root.id) if t.status == TaskStatus.FAILED]
            if failed and self.replan_on_failure:
                done = [f"- {t.goal}: {(t.result or '')[:300]}" for t in store.children(root.id)
                        if t.status == TaskStatus.SUCCEEDED]
                fails = [f"- {t.goal}: {t.error}" for t in failed]
                extra = self.planner.replan(goal, done, fails)
                if extra:
                    replanned = True
                    self.bus.post(channel, self.manager_id, "Re-planning after failure:\n" +
                                  "\n".join(f"  {s.id}. [{s.assignee}] {s.goal}" for s in extra),
                                  kind=MessageKind.SYSTEM, task_id=root.id)
                    new_tasks = self._create_tasks(extra, root, store)
                    self._execute(new_tasks, store, channel)
                    if all(t.status == TaskStatus.SUCCEEDED for t in new_tasks):
                        for t in failed:  # recovered: superseded by the re-plan
                            t.metadata["superseded"] = True
                            store.update(t)

            subtasks = store.children(root.id)
            unresolved = [t for t in subtasks if t.status != TaskStatus.SUCCEEDED and not t.metadata.get("superseded")]
            final = self._synthesize(goal, subtasks, self._context)
            root.status = TaskStatus.FAILED if unresolved else TaskStatus.SUCCEEDED
            root.result = final
        except PlanNotApproved as e:  # the human's decision, not a crash
            root.status, root.error = TaskStatus.FAILED, str(e)
        except Exception as e:  # an unexpected workflow error is a fatal run crash
            crashed = True
            root.status, root.error = TaskStatus.FAILED, f"{type(e).__name__}: {e}"
            if isinstance(e, LLMError):
                root.error = f"the AI service is not responding ({e}). Please try again in a few minutes."
            print(f"[{self.manager_id}] run failed: {root.error}", file=sys.stderr, flush=True)

        subtasks = store.children(root.id)
        ok = [t for t in subtasks if t.status == TaskStatus.SUCCEEDED]
        root.finished_at = time.time()
        store.update(root)
        self._score_plan_lessons(plan_lessons, root.status == TaskStatus.SUCCEEDED)
        self.bus.post(channel, self.manager_id, final or f"Run failed: {root.error}",
                      kind=MessageKind.TASK_RESULT, task_id=root.id)
        retries = sum(t.metadata.get("attempts", 1) - 1 for t in subtasks)
        append_run(self.runs_file, {
            "run_id": run_id, "kind": "team", "goal": goal[:500], "success": root.status == TaskStatus.SUCCEEDED,
            "subtasks_total": len(subtasks), "subtasks_succeeded": len(ok), "retries": retries,
            "replanned": replanned, "error": root.error, "crashed": crashed, **stop_clock(clock, self.human, self.llm)})
        return RunReport(
            run_id=run_id, goal=goal, success=root.status == TaskStatus.SUCCEEDED, crashed=crashed, final_answer=final,
            subtasks_total=len(subtasks), subtasks_succeeded=len(ok), duration_s=root.finished_at - t0,
            tasks=[t.model_dump(mode="json") for t in store.tasks.values()],
            plan=plan.model_dump() if plan else None, error=root.error,
            retries=sum(t.metadata.get("attempts", 1) - 1 for t in subtasks), replanned=replanned,
        )

    def _recall_for_plan(self, goal: str, root: Task, run_id: str, channel: str) -> list:
        """Lessons the planner sees: they come from the coordinator's memory and are shown in the chat."""
        if not self.learn_enabled:
            return []
        try:
            agent = self.registry.get(self.manager_id)
            lessons = retrieve_for_planning(agent.memory, goal, k=agent.settings.memory.top_k)
            if lessons:
                agent.post_recall(lessons, Task(id=root.id, goal=goal, metadata={"run_id": run_id}), channel,
                                  purpose=" for the plan")
            return lessons
        except Exception as e:   # memory is best effort; never break the run
            print(f"[controller] no lessons for the plan: {e}")
            return []

    def _score_plan_lessons(self, lessons: list, success: bool) -> None:
        if lessons:
            try:
                self.registry.get(self.manager_id).memory.mark_used([r.id for r in lessons], success)
            except Exception as e:
                print(f"[controller] plan lessons not scored: {e}")

    def _learn_from_human(self, feedback: str, goal: str, run_id: str) -> None:
        """The human's feedback on a rejected plan becomes a lesson for the coordinator, who plans."""
        if not self.learn_enabled:
            return
        try:
            from ..memory import record_human_feedback
            agent = self.registry.get(self.manager_id)
            record_human_feedback([agent.memory], feedback, goal, "plan",
                                  {"run_id": run_id, **getattr(agent, "origin", {})})
        except Exception as e:   # memory is best effort; never break the run
            print(f"[controller] plan feedback not saved: {e}")

    def _negotiate(self, plan: Plan, channel: str, task_id: str) -> Plan:
        """Every agent bids on the plan's sub-tasks (also on a plan revised after the human's feedback)."""
        if not self.negotiate:
            return plan
        specs = {a.id: a.spec for a in self.registry.all()}
        return self.planner.negotiate(
            plan, specs, post=lambda s, t: self.bus.post(channel, s, t, kind=MessageKind.CHAT, task_id=task_id))

    # ------------------------------------------------------------------ execution
    def _create_tasks(self, subtasks: list[SubtaskPlan], root: Task, store: TaskStore) -> list[Task]:
        local: dict[str, Task] = {}
        for s in subtasks:
            local[s.id] = store.add(Task(goal=s.goal, parent_id=root.id, assignee=s.assignee,
                                         created_by=self.manager_id,
                                         metadata={"local_id": s.id, "run_id": store.run_id}))
        for s in subtasks:  # map local dependency ids -> real task ids
            local[s.id].depends_on = [local[d].id for d in s.depends_on if d in local]
            store.update(local[s.id])
        return list(local.values())

    def _execute(self, tasks: list[Task], store: TaskStore, channel: str) -> None:
        """Run tasks in dependency waves; each wave runs in parallel (if enabled)."""
        pending = list(tasks)
        ids = {t.id for t in tasks}
        finished: set[str] = set()
        while pending:
            ready = [t for t in pending if all(d in finished or d not in ids for d in t.depends_on)]
            if not ready:  # dependency cycle -> break it by running the first one
                ready = pending[:1]
            for t in ready:
                pending.remove(t)
            if self.parallel and len(ready) > 1:
                with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                    list(pool.map(lambda t: self._run_subtask(t, store, channel), ready))
            else:
                for t in ready:
                    self._run_subtask(t, store, channel)
            finished.update(t.id for t in ready)

    def _run_subtask(self, task: Task, store: TaskStore, channel: str) -> None:
        try:
            deps = [store.get(d) for d in task.depends_on]
            failed = [d for d in deps if d.status != TaskStatus.SUCCEEDED]
            if failed:
                task.status, task.error = TaskStatus.FAILED, f"Dependency failed: {[d.id for d in failed]}"
                store.update(task)
                return
            context = self._dependency_context(task, deps, store)
            if getattr(self, "_context", ""):
                context = f"## Conversation with the human so far\n{self._context}\n\n{context}"
            if getattr(self, "_request", ""):
                context = _request_block(self._request) + context
            agent = self.registry.get(task.assignee)
            task.status, task.started_at = TaskStatus.RUNNING, time.time()
            store.update(task)
            self.bus.post(channel, self.manager_id, f"@{task.assignee} {task.goal}",
                          kind=MessageKind.TASK_ASSIGN, task_id=task.id)

            out: AgentOutcome | None = None
            attempts = 0
            for attempt in range(1 + max(0, self.max_retries)):
                attempts = attempt + 1
                task.metadata["attempts"] = attempts
                store.update(task)
                ctx = context
                if out is not None:  # retry with the previous failure as context
                    if out.answer and "Step limit" in (out.error or ""):
                        ctx += (f"\n\n## Your previous attempt ran out of steps. Progress so far:\n{out.answer}\n"
                                "Continue from this progress (files you saved are still in your workspace); "
                                "don't redo finished work.")
                    else:
                        ctx += (f"\n\n## Your previous attempt FAILED\nError: {out.error}\nAnswer: {out.answer}\n"
                                "Try a different approach.")
                    self.bus.post(channel, self.manager_id, f"Retrying {task.id} (attempt {attempts})",
                                  kind=MessageKind.SYSTEM, task_id=task.id)
                out = agent.run_task(task, context=ctx, channel=channel)
                if out.success:
                    break

            task.finished_at = time.time()
            task.status = TaskStatus.SUCCEEDED if out and out.success else TaskStatus.FAILED
            task.result, task.error = (out.answer, out.error) if out else ("", "no outcome")
            task.artifacts = sorted(self._artifacts_from_log(task))
            if task.status == TaskStatus.SUCCEEDED:
                note = self._hand_back_edits(task, channel)
                if note:
                    task.result = f"{task.result}\n\n{note}".strip()
            task.metadata.update({"steps": out.steps if out else 0, "attempts": attempts,
                                  "tool_calls": out.tool_calls if out else []})
        except Exception as e:  # keep one broken sub-task from killing the run
            task.status, task.error, task.finished_at = TaskStatus.FAILED, f"{type(e).__name__}: {e}", time.time()
        store.update(task)

    def _dependency_context(self, task: Task, deps: list[Task], store: TaskStore | None = None) -> str:
        """Results of the direct dependencies, plus the files of EVERY earlier step this one builds on.
        Only passing direct dependencies lost work: a release step after a bug-fix step never got the
        original code, and a reviewer after the editor never got the reporter's evidence."""
        earlier = [t for t in self._ancestors(task, store) if t.id not in task.depends_on] if store else []
        shared_by: dict[str, list[str]] = {}
        # oldest first, so a file changed again by a later step arrives in its latest version
        for d in sorted([*earlier, *deps], key=lambda t: t.finished_at or 0):
            if d.assignee == task.assignee or d.status != TaskStatus.SUCCEEDED:
                continue
            for art in d.artifacts:
                try:
                    rel = Path(self._rel_to_workspace(d.assignee, art)).as_posix()
                    self.sandbox.share(d.assignee, rel, task.assignee)
                    if rel not in shared_by.setdefault(d.id, []):
                        shared_by[d.id].append(rel)
                except Exception:
                    continue
        parts = []
        for d in deps:
            files = shared_by.get(d.id)
            note = f" (files in inbox/{d.assignee}/: {', '.join(files)})" if files else ""
            parts.append(f"### Result from {d.assignee} for '{d.goal[:80]}'{note}\n{d.result}")
        older = [f"- {d.assignee}: '{d.goal[:80]}' -> inbox/{d.assignee}/: {', '.join(shared_by[d.id])}"
                 for d in earlier if shared_by.get(d.id)]
        if older:
            parts.append("### Files from earlier steps this one builds on\n" + "\n".join(older))
        return "\n\n".join(parts)

    @staticmethod
    def _ancestors(task: Task, store: TaskStore) -> list[Task]:
        """Every step this one depends on, directly or through other steps (cycle-safe)."""
        seen: dict[str, Task] = {}
        todo = list(task.depends_on)
        while todo:
            tid = todo.pop()
            if tid in seen or tid == task.id:
                continue
            try:
                seen[tid] = store.get(tid)
            except (KeyError, FileNotFoundError):
                continue
            todo.extend(seen[tid].depends_on)
        return list(seen.values())

    def _artifacts_from_log(self, task: Task) -> set[str]:
        agent = self.registry.get(task.assignee)
        artifacts = set()
        for entry in list(agent.gateway.call_log):
            if entry.get("task") != task.id:
                continue
            for artifact in entry.get("artifacts", []):
                try:
                    relative = self._rel_to_workspace(task.assignee, artifact)
                    path = self.sandbox.resolve(task.assignee, str(relative))
                    if path.is_file():
                        artifacts.add(str(path))
                except (ValueError, OSError):
                    continue
        return artifacts

    def _hand_back_edits(self, task: Task, channel: str) -> str:
        """A reviewer that edits a teammate's file only changes its own inbox copy. Copy those edits back to
        the author's file (keeping the author's previous version under _scratch/) so the correction is
        really made. If the author changed the file during the review, keep the author's version and say so.
        In-class test 9: the editor-in-chief fixed the caption in its copy and the article never changed."""
        import shutil

        team = set(self.registry.ids())
        applied, skipped = [], []
        for art in task.artifacts:
            try:
                parts = self._rel_to_workspace(task.assignee, art).parts
            except ValueError:
                continue
            if len(parts) < 3 or parts[0] != "inbox" or parts[1] not in team or parts[1] == task.assignee:
                continue
            author, rel = parts[1], Path(*parts[2:]).as_posix()
            try:
                src = self.sandbox.resolve(task.assignee, Path(*parts).as_posix())
                dst = self.sandbox.resolve(author, rel)
                if not src.is_file() or not dst.is_file():
                    continue          # only edits to a file the author has; new files stay with the reviewer
                if src.read_bytes() == dst.read_bytes():
                    continue
                if task.started_at and dst.stat().st_mtime > task.started_at:
                    skipped.append(f"{author}:{rel}")
                    continue
                backup = self.sandbox.resolve(author, f"_scratch/before-{task.id}/{rel}")
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup)
                shutil.copyfile(src, dst)
                applied.append(f"{author}:{rel}")
            except Exception:
                continue
        lines = []
        if applied:
            lines.append(f"Edits to teammates' files were applied to the originals: {', '.join(applied)}.")
        if skipped:
            lines.append(f"Not applied, the author changed the file during this step: {', '.join(skipped)}. "
                         "The author should merge the edits from the reviewer's inbox copy.")
        if lines:
            self.bus.post(channel, self.manager_id, " ".join(lines), kind=MessageKind.SYSTEM, task_id=task.id)
        return " ".join(lines)

    def _rel_to_workspace(self, agent_id: str, path: str) -> Path:
        return Path(path).resolve().relative_to(self.sandbox.workspace(agent_id).resolve())

    # ------------------------------------------------------------------ helpers
    def _synthesize(self, goal: str, subtasks: list[Task], conversation: str = "") -> str:
        if len(subtasks) == 1 and subtasks[0].result:
            return subtasks[0].result
        results = "\n\n".join(
            f"### [{t.status.value}] {t.assignee}: {t.goal}\n{t.result or t.error}" for t in subtasks)
        prompt = SYNTH_PROMPT.format(goal=goal, results=results)
        if conversation:
            prompt += f"\n\n## Conversation with the human (already happened)\n{conversation[-4000:]}"
        try:
            return self.llm.chat([{"role": "user", "content": prompt}]).content
        except Exception:
            return results

    @staticmethod
    def _plan_text(plan: Plan) -> str:
        lines = ["Plan:"]
        for s in plan.subtasks:
            dep = f" (after {', '.join(s.depends_on)})" if s.depends_on else ""
            lines.append(f"  {s.id}. [{s.assignee}] {s.goal}{dep}")
        return "\n".join(lines)


MAX_REQUEST_CHARS = 20000


def _request_block(request: str) -> str:
    """The human's request word for word: data, rules and limits in it (e.g. mock materials, word counts)
    are lost if a sub-task only sees the planner's one-line summary or the shortened chat history."""
    text = request if len(request) <= MAX_REQUEST_CHARS else request[:MAX_REQUEST_CHARS] + "\n...[truncated]"
    return ("## The human's original request (verbatim; your step is only part of it, "
            "but follow its materials and constraints)\n" + text + "\n\n")
