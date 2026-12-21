"""Single-agent loop: reason -> call tools -> observe -> ... -> finish, inside the agent's sandbox.

Uses native function calling (DeepSeek supports the OpenAI `tools` format).
Built-in tools every agent gets (not in the gateway):
    finish(answer, success)          end the task with a result
    ask_human(question)              HITL clarification (pauses until the human answers)
    delegate(agent_id, task)         hand a sub-task to another specialised agent and wait for its result
    send_message(channel, content)   post to a group chat or DM
Memory: relevant lessons are retrieved before the task and a reflection is stored after it.
"""
from __future__ import annotations

from contextlib import nullcontext

import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.runlog import active_task
from ..core.schemas import AgentOutcome, MessageKind, Task, ToolResult
from ..memory import JsonMemoryStore, format_lessons, memory_file, origin, reflect, retrieve
from ..settings import AgentSpec
from ..tools.gateway import ToolContext, ToolGateway

if TYPE_CHECKING:
    from ..human.approvals import HumanInterface
    from ..sandbox.manager import SandboxManager
    from ..settings import Settings

# (from_agent, to_agent, goal, depth) -> AgentOutcome
DelegateFn = Callable[[str, str, str, int], AgentOutcome]

SYSTEM_TEMPLATE = """You are **{agent_id}**, the {role} agent in a multi-agent team.
Your role: {description}

## Team members you can delegate to (with the `delegate` tool)
{team}

## Your environment
- You have a PRIVATE workspace folder. All file paths are relative to it. Other agents cannot see it.
  Files other agents shared with you appear under `inbox/<agent>/`. Use `share_file` to give a file
  to a teammate (e.g. code to the tester); files made for you through `delegate` come back automatically.
  Shared files keep their folders; use `copy_files` (if you have it) to bring them into your own folders.
  Files in your inbox are COPIES. If you correct a teammate's file, edit the copy in your inbox (your
  edits are passed back to its author when your step ends) or tell the author what to change.
- Write documents as Markdown (.md) or plain text (.txt); code uses its normal format (.py, .js, ...).
  Use another format ONLY if the human asked for it, or the task can't be done in .md/.txt (e.g. slides
  presented in a browser, an interactive app). The only other format is one self-contained .html file
  (CSS/JS inline). If the human didn't ask for HTML, they will be asked to approve it; if they decline,
  deliver Markdown/text. Never PDF, Word, PowerPoint or Excel.
- Deliverables must run on the human's computer without installing anything extra: Python standard
  library only, or a single .html file that opens in a browser. Say exactly how to open or run them.
- Available tools: {tools}

## Lessons from your past tasks (use them!)
{lessons}

## Rules
1. Think step by step, then act with tools. Verify your work (e.g. run code you wrote). If the task has a
   deliverable file, save a first version early, then improve it, so work is never lost.
2. If the task is ambiguous or missing information you cannot reasonably assume, call `ask_human`.
3. Critical actions (deleting files, pushing code) will be shown to the human for approval automatically.
   Delete files only with `delete_file`, never from code. If the human denies an action, stop: don't try
   the same thing another way.
4. If part of the task clearly belongs to another specialist, `delegate` it with a precise, self-contained instruction.
5. When done, call `finish` with your answer. If you could not complete the task, call `finish` with
   success=false and say why in one sentence.
6. The `finish` answer IS your reply to the human, written directly to them (e.g. "Hi! We are...", not
   "I answered the human"). Don't use `send_message` to reply to the human who gave you the task.
7. Never use one tool as a substitute for a tool you don't have (e.g. emptying a file instead of deleting
   it). If you lack the tool, change nothing and `finish` with success=false, saying which tool is missing.
8. Keep the `finish` answer SHORT but complete (usually 1-5 lines): the result first, then only what the
   human needs: key facts or numbers, file paths, errors, and what you need from them. Don't list the steps
   you took, repeat the request, or offer a menu of options. If they asked for text (a poem, an answer),
   give the text; if you saved it to a file, give the path and a one-line summary instead of the full text.
"""

BUILTIN_TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "finish",
        "description": "End the task and report the final result.",
        "parameters": {"type": "object", "properties": {
            "answer": {"type": "string", "description": "Final answer / summary of what was done."},
            "success": {"type": "boolean", "description": "False if the task could not be completed."},
        }, "required": ["answer"]}}},
    {"type": "function", "function": {
        "name": "ask_human",
        "description": "Ask the human a clarification question and wait for the reply.",
        "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "delegate",
        "description": "Assign a sub-task to another agent and wait for its result.",
        "parameters": {"type": "object", "properties": {
            "agent_id": {"type": "string"},
            "task": {"type": "string", "description": "Self-contained instruction for that agent."},
        }, "required": ["agent_id", "task"]}}},
    {"type": "function", "function": {
        "name": "share_file",
        "description": "Copy one of your files into another agent's inbox (inbox/<your id>/<same path>). "
                       "This is the only way another agent can see your work.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "File in your workspace."},
            "agent_id": {"type": "string", "description": "Who should receive it."},
        }, "required": ["path", "agent_id"]}}},
    {"type": "function", "function": {
        "name": "send_message",
        "description": "Post a message to a chat channel ('group:main' or 'dm:<agent_id>').",
        "parameters": {"type": "object", "properties": {
            "channel": {"type": "string"}, "content": {"type": "string"},
        }, "required": ["channel", "content"]}}},
]


class Agent:
    def __init__(
        self,
        spec: AgentSpec,
        llm: Any,
        gateway: ToolGateway,
        sandbox: "SandboxManager",
        bus: MessageBus,
        settings: "Settings",
        human: "HumanInterface | None" = None,
        team: dict[str, AgentSpec] | None = None,
    ):
        self.spec = spec
        self.id = spec.id
        self.llm = llm
        self.gateway = gateway
        self.sandbox = sandbox
        self.bus = bus
        self.settings = settings
        self.human = human
        self.team = team or {}
        self.delegate_fn: DelegateFn | None = None
        self.workspace = sandbox.workspace(self.id)
        self.memory = JsonMemoryStore(
            self.id, memory_file(settings.memory.scope, sandbox.root, self.id),
            consolidate_every=settings.memory.consolidate_every,
        )
        self.origin = origin(sandbox.root)   # team / conversation this agent works in (lesson provenance)

    # ------------------------------------------------------------------ prompt
    def system_prompt(self, goal: str) -> str:
        return self._build_prompt(goal)[0]

    def _build_prompt(self, goal: str) -> tuple[str, list]:
        """Returns (system prompt, memory records that were injected)."""
        if self.spec.system_prompt:
            policy = (
                "Platform output constraint: documents use Markdown (.md) or plain text (.txt). Use a "
                "self-contained .html file only if the human asked for it or the task can't be done in "
                ".md/.txt (the human approves HTML they didn't ask for). Never PDF, Word, PowerPoint or Excel."
            )
            return f"{self.spec.system_prompt.rstrip()}\n\n{policy}", []
        team = "\n".join(f"- {a.id} ({a.role}): {a.description}" for a in self.team.values() if a.id != self.id)
        used = retrieve(self.memory, goal, k=self.settings.memory.top_k) if self.settings.memory.enabled else []
        prompt = SYSTEM_TEMPLATE.format(
            agent_id=self.id, role=self.spec.role, description=self.spec.description,
            team=team or "(none)", tools=", ".join(self.spec.tools) or "(none)", lessons=format_lessons(used),
        )
        return prompt, used

    # ------------------------------------------------------------------ main loop
    def run_task(self, task: Task, context: str = "", channel: str = DEFAULT_GROUP, depth: int = 0,
                 learn: bool = True) -> AgentOutcome:
        user_msg = f"## Task\n{task.goal}"
        if context:
            user_msg += f"\n\n## Context from teammates / previous steps\n{context}"
        system, used_lessons = self._build_prompt(task.goal)
        if used_lessons:
            self.post_recall(used_lessons, task, channel)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ]
        tools = self.gateway.schemas(self.spec.tools) + BUILTIN_TOOLS
        ctx = ToolContext(agent_id=self.id, workspace=self.workspace, sandbox=self.sandbox,
                          settings=self.settings, human=self.human, task_id=task.id)
        calls: list[dict[str, Any]] = []
        max_steps = self.settings.runtime.max_agent_steps
        run_id = task.metadata.get("run_id") or task.id
        self.bus.post(channel, self.id, f"Starting: {task.goal[:200]}", kind=MessageKind.SYSTEM,
                      task_id=task.id, metadata={"event": "task_started", "run_id": run_id, "goal": task.goal,
                                                "parent_id": task.parent_id,
                                                "delegated": bool(task.metadata.get("delegated"))})

        outcome: AgentOutcome | None = None
        step = 0
        nudged = False
        try:
            for step in range(1, max_steps + 1):
                if max_steps > STEP_WARNING and step == max_steps - STEP_WARNING + 1:
                    messages.append({"role": "user", "content": STEP_WARNING_MSG.format(n=STEP_WARNING)})
                _trim_context(messages)
                resp = self.llm.chat(messages, tools=tools)
                messages.append(resp.assistant_message())

                if not resp.tool_calls:
                    # The model answered in plain text; nudge it to use finish (once), else accept.
                    if step < max_steps and not nudged:
                        nudged = True
                        messages.append({"role": "user", "content": "If you are done, call `finish` with your answer. Otherwise continue using tools."})
                        continue
                    outcome = AgentOutcome(task_id=task.id, agent_id=self.id, success=True,
                                           answer=resp.content, steps=step, tool_calls=calls)
                    break

                for tc in resp.tool_calls:
                    if tc.name == "finish":
                        outcome = AgentOutcome(
                            task_id=task.id, agent_id=self.id,
                            success=bool(tc.arguments.get("success", True)),
                            answer=str(tc.arguments.get("answer", "")), steps=step, tool_calls=calls,
                        )
                        result = ToolResult(ok=True, output="finished")
                    else:
                        tool_started = time.time()
                        self.bus.post(channel, self.id, f"Running {tc.name}", kind=MessageKind.SYSTEM,
                                      task_id=task.id,
                                      metadata={"event": "tool_started", "tool": tc.name, "run_id": run_id})
                        scope = (self.human.task_context(task.id)
                                 if hasattr(self.human, "task_context") else nullcontext())
                        with scope:
                            token = active_task.set((run_id, task.id))
                            try:
                                result = self._call_tool(ctx, tc.name, tc.arguments, channel, depth)
                            finally:
                                active_task.reset(token)
                        self.bus.post(channel, self.id, f"{tc.name}: {'OK' if result.ok else 'failed'}",
                                      kind=MessageKind.SYSTEM, task_id=task.id,
                                      metadata={"event": "tool_finished", "tool": tc.name,
                                                "run_id": run_id, "ok": result.ok, "error": result.error,
                                                "duration_s": round(time.time() - tool_started, 3)})
                        calls.append({"tool": tc.name, "args": _short(tc.arguments), "ok": result.ok})
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": result.to_llm()})
                if outcome:
                    break
            if outcome is None:  # out of steps: keep a progress note so a retry can continue, not restart
                outcome = AgentOutcome(task_id=task.id, agent_id=self.id, success=False,
                                       answer=self._progress_note(messages), steps=step, tool_calls=calls,
                                       error=f"Step limit ({max_steps}) reached without finishing.")
        except Exception as e:  # LLM outage etc. -> a failed (not crashed) task
            outcome = AgentOutcome(task_id=task.id, agent_id=self.id, success=False, answer="",
                                   steps=step, tool_calls=calls, error=f"{type(e).__name__}: {e}")

        text = outcome.answer
        if outcome.error:
            text = f"FAILED: {outcome.error}" + (f"\nProgress so far:\n{outcome.answer}" if outcome.answer else "")
        self.bus.post(channel, self.id, text,
                      kind=MessageKind.TASK_RESULT, task_id=task.id,
                      metadata={"success": outcome.success, "run_id": run_id})
        if learn and self.settings.memory.enabled:
            self.learn(task.goal, outcome, run_id=run_id)
            try:  # evolution signal: which injected lessons were present when we succeeded/failed
                self.memory.mark_used([r.id for r in used_lessons], outcome.success)
            except Exception as e:
                print(f"[{self.id}] mark_used failed: {e}")
        return outcome

    # ------------------------------------------------------------------ tools
    def _call_tool(self, ctx: ToolContext, name: str, args: dict[str, Any], channel: str, depth: int) -> ToolResult:
        if name == "ask_human":
            if self.human is None:
                return ToolResult(ok=False, error="No human available; make a reasonable assumption.")
            answer = self.human.ask(self.id, str(args.get("question", "")), channel)
            self.sandbox.note_human_text(answer)
            return ToolResult(ok=True, output=answer)
        if name == "send_message":
            self.bus.post(str(args.get("channel", channel)), self.id, str(args.get("content", "")))
            return ToolResult(ok=True, output="sent")
        if name == "delegate":
            return self._delegate(str(args.get("agent_id", "")), str(args.get("task", "")), depth)
        if name == "share_file":
            return self._share(str(args.get("path", "")), str(args.get("agent_id", "")))
        return self.gateway.dispatch(ctx, name, args, self.spec.tools)

    def _share(self, path: str, to_agent: str) -> ToolResult:
        if to_agent == self.id or to_agent not in self.team:
            return ToolResult(ok=False, error=f"Unknown or invalid agent '{to_agent}'. Team: {list(self.team)}")
        try:
            dst = self.sandbox.share(self.id, path, to_agent)
        except Exception as e:
            return ToolResult(ok=False, error=f"Could not share '{path}': {e}")
        rel = dst.relative_to(self.sandbox.workspace(to_agent).resolve()).as_posix()
        return ToolResult(ok=True, output=f"Shared. {to_agent} can read it at {rel}")

    def _outputs(self, agent_id: str) -> dict[str, tuple[int, float]]:
        ws = self.sandbox.workspace(agent_id)
        return {rel: (size, (ws / rel).stat().st_mtime) for rel, size in self.sandbox.list_outputs(agent_id)}

    _FILE_REF = re.compile(
        r"(?<![\w/.-])(?:\./)?((?:[\w-]+/)*[\w-]+\.(?:md|txt|csv|json|py|html|css|js|yaml|yml|toml|sql))\b")

    def _files_mentioned(self, goal: str, limit: int = 10) -> list[str]:
        """Files the task text names that exist in this agent's own workspace (its inbox included).
        A bare name such as `memo.md` also matches a single file of that name anywhere in the workspace."""
        ws = self.sandbox.workspace(self.id).resolve()
        found: list[str] = []
        for ref in dict.fromkeys(self._FILE_REF.findall(goal)):
            target = None
            try:
                p = self.sandbox.resolve(self.id, ref)
                target = p if p.is_file() else None
            except Exception:
                target = None
            if target is None and "/" not in ref:
                hits = [h for h in ws.rglob(ref) if h.is_file() and not h.is_symlink()
                        and "_scratch" not in h.relative_to(ws).parts]
                target = hits[0] if len(hits) == 1 else None
            if target is not None:
                rel = target.relative_to(ws).as_posix()
                if rel not in found:
                    found.append(rel)
            if len(found) >= limit:
                break
        return found

    def _delegate(self, to_agent: str, goal: str, depth: int) -> ToolResult:
        if self.delegate_fn is None:
            return ToolResult(ok=False, error="Delegation is not available in this context.")
        if to_agent == self.id:
            return ToolResult(ok=False, error="You cannot delegate to yourself.")
        if to_agent not in self.team:
            return ToolResult(ok=False, error=f"Unknown agent '{to_agent}'. Team: {list(self.team)}")
        if depth >= self.settings.runtime.max_delegation_depth:
            return ToolResult(ok=False, error="Max delegation depth reached; do it yourself.")
        sent = []
        for rel in self._files_mentioned(goal):   # the files the task refers to travel with it
            try:
                dst = self.sandbox.share(self.id, rel, to_agent)
                sent.append(dst.relative_to(self.sandbox.workspace(to_agent).resolve()).as_posix())
            except Exception:
                continue
        if sent:
            goal += "\n\nFiles sent to you with this task (read them in your workspace): " + ", ".join(sent)
        before = self._outputs(to_agent)
        out = self.delegate_fn(self.id, to_agent, goal, depth + 1)
        text = f"[{to_agent}] success={out.success}\n{out.answer or out.error}"
        changed = [rel for rel, meta in self._outputs(to_agent).items() if before.get(rel) != meta]
        received = []
        for rel in changed[:20]:   # the work comes back to whoever asked for it
            try:
                self.sandbox.share(to_agent, rel, self.id)
                received.append(Path(rel).as_posix())
            except Exception:
                continue
        if received:
            text += f"\nFiles they produced are now in inbox/{to_agent}/: {', '.join(received)}"
        return ToolResult(ok=out.success, output=text, error=None if out.success else out.error)

    # ------------------------------------------------------------------ memory
    def _progress_note(self, messages: list[dict[str, Any]]) -> str:
        """One extra call without tools: what was done and what is left (empty if the call fails)."""
        try:
            _trim_context(messages)
            resp = self.llm.chat(messages + [{"role": "user", "content": PROGRESS_PROMPT}], max_tokens=4000)
            note = (resp.content or "").strip()
        except Exception:
            note = ""
        return note or self._fallback_note(messages)

    def _fallback_note(self, messages: list[dict[str, Any]]) -> str:
        """Built without the LLM: files in the workspace and the last actions, so a retry never starts blind."""
        files = [rel for rel, _ in self.sandbox.list_outputs(self.id)][:30]
        actions = []
        for m in messages[-12:]:
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                actions.append(f"{fn.get('name')}({str(fn.get('arguments', ''))[:80]})")
        return ("- Files in my workspace: " + (", ".join(files) or "none") +
                "\n- Last actions: " + ("; ".join(actions[-6:]) or "none"))

    def learn(self, goal: str, outcome: AgentOutcome, *, run_id: str | None = None) -> None:
        if outcome.error and outcome.error.startswith(("LLMError", "LLMFatalError")):
            return  # infrastructure outage, not a lesson about the task
        try:
            record = reflect(self.llm, self.id, goal, outcome)
            record.metadata["run_id"] = run_id or outcome.task_id
            record.metadata.update(self.origin)
            record.metadata["sources"] = [{"run_id": run_id or outcome.task_id,
                                           "task_id": outcome.task_id, "ts": record.ts, **self.origin}]
            self.memory.add(record)
        except Exception as e:
            print(f"[{self.id}] memory write failed: {e}")

    def post_recall(self, lessons: list, task: Task, channel: str, purpose: str = "") -> None:
        """Show which lessons were placed in the prompt and where they were learned (evidence of memory use)."""
        here = self.origin
        items = []
        for r in lessons:
            src = {k: r.metadata.get(k) for k in ("team", "chat", "run_id")}
            items.append({"id": r.id, "from_failure": not r.success,
                          "human_feedback": r.metadata.get("human_feedback"),
                          "same_chat": bool(src.get("chat")) and src.get("chat") == here.get("chat"),
                          "team": src.get("team"), "chat": src.get("chat"), "run_id": src.get("run_id"),
                          "task_goal": r.task_goal[:120], "lesson": r.lesson[:200]})
        other = sum(1 for i in items if not i["same_chat"])
        human = sum(1 for i in items if i["human_feedback"])
        failed = sum(1 for i in items if i["from_failure"])
        text = (f"Recalled {len(items)} lesson(s) from memory{purpose}: {other} from earlier tasks or chats, "
                f"{failed} from failures, {human} from the human's feedback.")
        self.bus.post(channel, self.id, text, kind=MessageKind.SYSTEM, task_id=task.id,
                      metadata={"event": "lessons_recalled", "run_id": task.metadata.get("run_id") or task.id,
                                "agent": self.id, "here": here, "purpose": purpose.strip(), "lessons": items})

    # ------------------------------------------------------------------ 1-on-1 chat
    def clarify(self, text: str, history: str, channel: str) -> str:
        """HITL for direct requests: if the request is ambiguous, pause and ask the human first.
        Returns extra context (the Q&A) to add to the task, or ''."""
        if self.human is None or not getattr(self.settings.human, "clarify_direct", True):
            return ""
        from ..human.clarify import clarifying_question
        question = clarifying_question(self.llm, self.id, text, history)
        if not question:
            return ""
        answer = self.human.ask(self.id, question, channel)
        self.sandbox.note_human_text(answer)
        return f"\n\n## Clarification from the human\nQ: {question}\nA: {answer}"

    def chat(self, text: str) -> str:
        """Private 1-on-1 DM with the human. The DM history (kept across restarts) is the context."""
        channel = f"dm:{self.id}"
        history = self.bus.transcript(channel, limit=12)
        self.sandbox.begin_request(text)
        self.bus.post(channel, "human", text)
        from ..core.runlog import record_single, run_clock
        clock = run_clock(self.human, self.llm)
        context = f"Recent DM history:\n{history}" if history else ""
        context += self.clarify(text, history, channel)
        task = Task(goal=text, assignee=self.id, metadata={"mode": "dm"})
        out = self.run_task(task, context=context, channel=channel)
        record_single(self.sandbox.root.parent, "dm", self.id, text, out, clock, self.human, self.llm)
        return out.answer or f"(failed: {out.error})"


STEP_WARNING = 5
STEP_WARNING_MSG = ("Only {n} steps left. Stop researching. Write your deliverable file now with what you have, "
                    "then call `finish`. If it is not complete, call `finish` with success=false and list what is "
                    "done and what is still missing.")
PROGRESS_PROMPT = ("You ran out of steps. In a few short bullet points: what you found or finished, which files "
                   "you saved, and what is still left to do. Plain text only.")


def _short(args: dict[str, Any], n: int = 300) -> dict[str, Any]:
    s = json.dumps(args, ensure_ascii=False)
    return args if len(s) <= n else {"_truncated": s[:n]}


def _trim_context(messages: list[dict[str, Any]], max_chars: int = 60000, keep_last: int = 6) -> None:
    """Context-window guard: when the history gets long, shorten old tool outputs in place."""
    total = sum(len(str(m.get("content") or "")) for m in messages)
    if total <= max_chars:
        return
    for m in messages[2:-keep_last]:
        if m.get("role") == "tool" and len(m.get("content") or "") > 400:
            m["content"] = m["content"][:400] + "\n...[older output trimmed]"
