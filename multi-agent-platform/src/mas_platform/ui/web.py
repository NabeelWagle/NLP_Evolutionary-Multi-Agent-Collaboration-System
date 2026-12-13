"""Minimal web UI: `mas ui` -> http://127.0.0.1:7860

- Team picker: the general team or a team imported from a test's role file; each has its own
  chat history, private agent folders and memory.
- Channel picker: the multi-agent + human group chat, or a private DM with one agent.
- Files tab: preview / download what agents produced; export for grading.
- Task progress: live tasks, dependencies, retries, details and collapsible tool activity.
- Results: run-scoped metrics, execution history and agent memory with provenance.
- Sidebar: new independent chats, persistent history, channels and team import; Files tab: export this chat.
- The chat refreshes every second, so you watch agents plan, bid, work and reply live.
- When an agent pauses for you (a clarification question or a permission request),
  a panel appears where you answer, approve or deny.
Agents run in a background thread; the web page only reads the message bus.
"""
from __future__ import annotations

import html
from contextlib import contextmanager
import re
import threading
import time
import uuid
from typing import Any

import gradio as gr

from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import MessageKind
from ..sandbox.formats import unsupported_document_extension
from . import dashboard
from .conversations import ConversationStore, LEGACY

class WebHuman:
    """HumanInterface for the web UI: an agent's ask()/approve() blocks until the human answers in
    the browser (or the timeout passes: questions get a 'use your judgement' answer, approvals are denied)."""

    def __init__(self, bus: MessageBus | None = None, timeout_s: int = 600):
        self.bus = bus
        self.timeout_s = timeout_s
        self.pending: dict[str, Any] | None = None
        self._one_at_a_time = threading.Lock()   # parallel agents queue up for the human
        self._task = threading.local()
        self.questions_asked: list[tuple[str, str]] = []
        self.approvals_requested: list[tuple[str, str]] = []
        self.decisions: list[dict[str, Any]] = []
        self.wait_s = 0.0      # total time spent waiting for the human (excluded from agent time)

    @contextmanager
    def task_context(self, task_id: str):
        previous = getattr(self._task, "id", None)
        self._task.id = task_id
        try:
            yield
        finally:
            self._task.id = previous

    def _post(self, channel: str, sender: str, text: str, kind: MessageKind) -> None:
        if self.bus:
            self.bus.post(channel, sender, text, kind=kind, task_id=getattr(self._task, "id", None))

    def _wait(self, kind: str, agent_id: str, text: str, channel: str) -> Any:
        with self._one_at_a_time:
            item = {"id": uuid.uuid4().hex, "kind": kind, "agent": agent_id, "text": text,
                    "channel": channel, "event": threading.Event(), "answer": None,
                    "task_id": getattr(self._task, "id", None), "started": time.time()}
            self.pending = item
            t0 = time.time()
            item["event"].wait(self.timeout_s)
            self.wait_s += time.time() - t0
            self.pending = None
            return item["answer"]

    def respond(self, answer: Any, request_id: str | None = None) -> bool:
        """Called by the UI buttons. Returns False if nothing was waiting, or if the click was meant
        for an earlier request (so one click can never answer a request the human hasn't seen)."""
        item = self.pending
        if item is None or (request_id is not None and item["id"] != request_id):
            return False
        item["answer"] = answer
        item["event"].set()
        return True

    def ask(self, agent_id: str, question: str, channel: str = DEFAULT_GROUP) -> str:
        self.questions_asked.append((agent_id, question))
        self._post(channel, agent_id, f"❓ {question}", MessageKind.QUESTION)
        answer = self._wait("ask", agent_id, question, channel)
        answer = (answer or "").strip()
        self._post(channel, "human", answer or "(no answer)", MessageKind.CHAT)
        return answer or "(no answer — use your best judgement and state your assumption)"

    def approve(self, agent_id: str, action: str, channel: str = DEFAULT_GROUP) -> bool:
        self.approvals_requested.append((agent_id, action))
        self._post(channel, agent_id, f"⚠️ Requesting approval: {action}", MessageKind.APPROVAL_REQUEST)
        answer = self._wait("approve", agent_id, action, channel)
        ok = answer is True
        reason = "timeout" if answer is None else ("approved" if ok else "denied")
        self.decisions.append({"agent": agent_id, "action": action, "approved": ok, "reason": reason, "ts": time.time()})
        self._post(channel, "human", f"{'✅' if ok else '❌'} {reason}", MessageKind.CHAT)
        return ok


PALETTE = ["83,74,183", "29,158,117", "55,138,221", "212,83,126", "216,90,48", "99,153,34", "186,117,23"]
GROUP_LABEL = "Group chat"
_LEADING_EMOJI = re.compile(r"^[\U0001F000-\U0001FAFF←-⇿⌀-➿⬀-⯿️‍\s]+")
_STATUS_MARKS = ("🙋", "🏁")   # bids and winners: shown as small status lines
_CODE_LANG = {".py": "python", ".html": "html", ".htm": "html", ".md": "markdown", ".js": "javascript",
              ".css": "css", ".json": "json", ".sql": "sql", ".yaml": "yaml", ".yml": "yaml", ".sh": "shell"}

CSS = """
footer, .built-with, .api-docs, .settings { display: none !important; }
.gradio-container { max-width: 1180px !important; margin: 0 auto !important; }
#header { border-bottom: 1px solid var(--border-color-primary); padding-bottom: 10px; margin-bottom: 4px; align-items: flex-end; }
#title h2 { margin: 0 0 2px; font-weight: 600; }
#title p { margin: 0; opacity: .75; font-size: 14px; }
#status { text-align: right; }
.pill { display: inline-block; font-size: 13px; padding: 4px 12px; border-radius: 999px; font-weight: 600; border: 1px solid currentColor; }
.pill.ready { background: rgba(99,153,34,.14); color: #5fa02a; }
.pill.busy  { background: rgba(55,138,221,.14); color: #3d8fe0; }
.pill.wait  { background: rgba(239,159,39,.16); color: #d48a1a; }
.side-h { font-size: 12px; opacity: .6; margin: 10px 0 2px 4px; }
#channels .wrap { flex-direction: column !important; gap: 4px !important; }
#channels label { width: 100% !important; justify-content: flex-start !important; background: transparent !important;
                  border: 1px solid transparent !important; box-shadow: none !important; padding: 8px 10px !important; }
#channels label:hover { background: rgba(127,127,127,.10) !important; }
#channels label.selected { background: rgba(55,138,221,.14) !important; border-color: rgba(55,138,221,.5) !important; }
#chat-history { max-height: 28dvh; min-height: 60px; overflow-y: auto; flex: 0 1 auto !important;
                padding: 9px 7px 7px !important; }
#chat-history .wrap { flex-direction: column !important; gap: 3px !important; }
#chat-history label { position: relative; width: 100%; min-width: 0; height: 34px; min-height: 34px;
                      margin: 0; padding: 0 9px !important; box-sizing: border-box; justify-content: flex-start;
                      background: transparent !important; border: 1px solid transparent !important;
                      box-shadow: none !important; border-radius: 5px; }
#chat-history label > span { display: block; min-width: 0; width: 100%; margin: 0 !important;
                             white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; }
#chat-history label > input { position: absolute; width: 1px; height: 1px; margin: 0; opacity: 0;
                              clip-path: inset(50%); }
#chat-history label:hover { background: rgba(127,127,127,.08) !important; }
#chat-history label.selected { background: rgba(55,138,221,.14) !important; }
#chat-history label:focus-within { outline: 2px solid var(--color-accent); outline-offset: -2px; }
#sidebar > * { flex: 0 0 auto; }
#hitl { border: 1px solid rgba(239,159,39,.7) !important; background: rgba(239,159,39,.08) !important;
        border-radius: 12px !important; padding: 12px 14px !important; }
#hitl-text p { margin: 2px 0; }
.note { font-size: 13px; opacity: .75; }
#workspace { height: calc(100dvh - 140px); min-height: 300px; align-items: stretch; }
#sidebar { max-height: 100%; overflow-y: auto; flex-wrap: nowrap; }
#main-column { height: 100%; min-height: 0; flex-wrap: nowrap; }
#team-hint { flex: 0 0 auto; }
#workspace-tabs { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
#workspace-tabs > .tab-wrapper { flex: 0 0 auto; }
#workspace-tabs > .tabitem { flex: 1; min-height: 0; overflow-y: auto; }
#chat-panel { overflow-y: auto !important; }
/* Gradio wraps each tab in a Column; it must stretch too, or the chat collapses. */
#chat-panel > .column, #chat-stack { flex: 1 1 0; min-height: 0; flex-wrap: nowrap; }
#conversation { flex: 1 1 0 !important; min-height: min(360px, 40dvh) !important; height: auto !important; }
#conversation .wrapper { height: 100%; min-height: 0; }
#composer { flex: 0 0 auto; position: sticky; bottom: 0; z-index: 2;
            background: var(--body-background-fill); padding-top: 6px; align-items: flex-end; }
#hitl { flex: 0 0 auto; max-height: 30dvh; overflow-y: auto; }
.empty-note { padding: 12px 0; color: var(--body-text-color-subdued); }
.run-heading { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.dashboard-badge { padding: 3px 10px; border-radius: 999px; background: var(--background-fill-secondary); }
.task-progress { height: 6px; background: var(--background-fill-secondary); border-radius: 6px; overflow: hidden; }
.task-progress span { display: block; height: 100%; background: var(--color-accent); }
.task-result { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 260px; overflow-y: auto;
               background: var(--background-fill-secondary); border-radius: 8px; padding: 12px; }
.waiting-note { padding: 10px; background: rgba(239,159,39,.12); border-radius: 8px; }
.metric-cards { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 12px; }
.metric-card { display: flex; flex-direction: column; gap: 7px; padding: 16px; border-radius: 10px;
               background: var(--background-fill-secondary); min-width: 0; }
.metric-card strong { font-size: 26px; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.memory-lesson { padding: 12px 0; border-bottom: 1px solid var(--border-color-primary); overflow-wrap: anywhere; }
@media (pointer: coarse) { #chat-history label { min-height: 44px; } }
@media (max-height: 650px) and (min-width: 761px) {
  #workspace { height: calc(100dvh - 115px); min-height: 240px; }
  #title p, #team-hint { display: none; }
}
@media (max-width: 760px) {
  #workspace { height: auto; min-height: 0; flex-direction: column; flex-wrap: nowrap; }
  #sidebar { flex: 0 0 auto !important; max-height: 150px; min-width: 0 !important; }
  #channels .wrap { flex-direction: row !important; flex-wrap: wrap; gap: 4px !important; }
  #channels label { width: auto !important; padding: 5px 8px !important; }
  #main-column { flex: none !important; height: calc(100dvh - 250px); min-height: 280px; min-width: 0 !important; }
  #title p, #team-hint, .side-h { display: none; }
  #status { text-align: left; }
  #header > div { min-width: 0 !important; }
  .metric-cards { grid-template-columns: 1fr; }
}
"""

HISTORY_JS = """() => {
    const attach = () => {
        const history = document.getElementById('chat-history');
        if (!history) return false;
        const titles = () => history.querySelectorAll('label').forEach(label => {
            label.title = label.textContent.trim();
        });
        titles();
        new MutationObserver(titles).observe(history, {childList: true, subtree: true, characterData: true});
        return true;
    };
    if (!attach()) {
        const observer = new MutationObserver(() => { if (attach()) observer.disconnect(); });
        observer.observe(document.body, {childList: true, subtree: true});
    }
}"""


def _color(name: str, order: list[str]) -> str:
    if name == "system":
        return "136,135,128"
    return PALETTE[order.index(name) % len(PALETTE)] if name in order else PALETTE[sum(map(ord, name)) % len(PALETTE)]


def _tag(name: str, order: list[str]) -> str:
    rgb = _color(name, order)
    return (f"<span style='font-size:12px;font-weight:600;padding:2px 8px;border-radius:6px;"
            f"background:rgba({rgb},.18);color:rgb({rgb})'>{html.escape(name)}</span>")


def _format(m, order: list[str]) -> dict[str, str]:
    raw = m.content or ""
    if m.sender == "human":
        return {"role": "user", "content": _LEADING_EMOJI.sub("", raw) or raw}
    text = _LEADING_EMOJI.sub("", raw)
    status = m.kind in (MessageKind.SYSTEM, MessageKind.TASK_ASSIGN) or raw.startswith(_STATUS_MARKS)
    if status:   # plan, bids, assignments, "Starting: ...": one small grey line
        line = " ".join(text.split())
        line = html.escape(line[:220] + ("…" if len(line) > 220 else ""))
        return {"role": "assistant",
                "content": f"<span style='font-size:12px;opacity:.6'>{html.escape(m.sender)} · {line}</span>"}
    return {"role": "assistant", "content": f"{_tag(m.sender, order)}&nbsp; {text}"}


class TeamSessions:
    """One isolated platform per conversation; the legacy chat retains the team's original runtime."""

    def __init__(self, build: Any = None):
        from ..app import build_platform
        self._build = build or build_platform
        self._lock = threading.RLock()
        self.items: dict[Any, tuple[Any, WebHuman]] = {}
        self.busy: dict[Any, float | None] = {}
        self.active: dict[Any, dict] = {}
        self.stores: dict[str, ConversationStore] = {}

    @staticmethod
    def key(team: str, conversation_id: str | None = None):
        return team if conversation_id in (None, LEGACY) else (team, conversation_id)

    def conversations(self, team: str) -> ConversationStore:
        self.get(team)
        return self.stores[team]

    def choices(self, team: str) -> list[tuple[str, str]]:
        rows = self.conversations(team).all()
        with self._lock:
            choices = []
            for row in rows:
                key = self.key(team, row["id"])
                human = self.items.get(key, (None, None))[1]
                state = " · Waiting for you" if human and human.pending else (
                    " · Working" if self.busy.get(key) else "")
                choices.append((f"{row['title']}{state}", row["id"]))
            return choices

    def create(self, team: str) -> str:
        return self.conversations(team).create()

    def try_start(self, team: str, goal: str, channel: str, conversation_id: str | None = None) -> bool:
        """Claim a conversation before starting a worker, including submissions from another browser tab."""
        key = self.key(team, conversation_id)
        with self._lock:
            if self.busy.get(key):
                return False
            started = time.time()
            self.busy[key] = started
            self.active[key] = {"started": started, "goal": goal, "channel": channel}
            return True

    def finish(self, team: str, conversation_id: str | None = None) -> None:
        key = self.key(team, conversation_id)
        with self._lock:
            self.busy[key] = None
            self.active.pop(key, None)

    def get(self, team: str, conversation_id: str | None = None):
        key = self.key(team, conversation_id)
        with self._lock:
            if key not in self.items:
                human = WebHuman()
                if conversation_id in (None, LEGACY):
                    platform = self._build(human=human, team=team)
                    self.stores[team] = ConversationStore(platform.settings.runtime_path)
                else:
                    legacy, _ = self.get(team)
                    settings = legacy.settings.model_copy(deep=True)
                    settings.runtime.root_dir = str(self.stores[team].runtime(conversation_id))
                    platform = self._build(human=human, team=team, settings=settings)
                human.bus = platform.bus
                self.items[key] = (platform, human)
                self.busy.setdefault(key, None)
            return self.items[key]

    def waiting_elsewhere(self, team: str, conversation_id: str | None = None) -> str | None:
        key = self.key(team, conversation_id)
        with self._lock:
            for name, (platform, human) in self.items.items():
                if name != key and human.pending:
                    other_team, other_id = name if isinstance(name, tuple) else (name, LEGACY)
                    title = next(row["title"] for row in self.stores[other_team].all() if row["id"] == other_id)
                    return f"{platform.settings.team_title} / {title}"
        return None


def _labels(p) -> dict[str, str]:
    labels = {GROUP_LABEL: DEFAULT_GROUP}
    for spec in p.settings.agents:
        labels[f"{spec.id}  ·  {spec.role}"] = f"dm:{spec.id}"
    return labels



def build_ui(sessions: TeamSessions, start_team: str = "general"):
    from ..settings import list_teams

    names = {name for name, _ in list_teams()}          # the dropdown's value is the team name
    start_team = start_team if start_team in names else "general"
    start_chat = sessions.conversations(start_team).resolve(None)

    def team_choices() -> list[tuple[str, str]]:
        return [(title, name) for name, title in list_teams()]

    def team_of(value: str) -> str:
        return value if value in names else start_team

    def chat_of(team: str, conversation_id: str | None) -> str:
        return sessions.conversations(team).resolve(conversation_id)

    def render(team: str, label: str, conversation_id: str | None = None):
        p, _ = sessions.get(team, chat_of(team, conversation_id))
        order = p.registry.ids()
        messages = p.bus.history(_labels(p).get(label, DEFAULT_GROUP))
        return [_format(m, order) for m in messages
                if m.metadata.get("event") not in ("tool_started", "tool_finished")][-200:]

    def pill(cls: str, text: str) -> str:
        return f"<span class='pill {cls}'>{html.escape(text)}</span>"

    def refresh(title: str, label: str, last_len: int, conversation_id: str | None = None):
        team = team_of(title)
        conversation_id = chat_of(team, conversation_id)
        p, human = sessions.get(team, conversation_id)
        msgs = p.bus.history(_labels(p).get(label, DEFAULT_GROUP))
        visible_messages = render(team, label, conversation_id)
        chat = visible_messages if len(msgs) != last_len else gr.update()
        pend = human.pending
        since = sessions.busy.get(sessions.key(team, conversation_id))
        if pend:
            status = pill("wait", "Waiting for you")
            verb = "has a question" if pend["kind"] == "ask" else "needs your permission"
            card_text = f"**{pend['agent']} {verb}**\n\n{pend['text']}"
        elif since:
            status = pill("busy", f"Agents working… {time.time() - since:.0f}s")
            card_text = ""
        elif other := sessions.waiting_elsewhere(team, conversation_id):
            status = pill("wait", f"{other} is waiting for you")
            card_text = ""
        else:
            status = pill("ready", "Ready")
            card_text = ""
        is_q = bool(pend and pend["kind"] == "ask")
        is_a = bool(pend and pend["kind"] == "approve")
        return (chat, len(msgs), status, gr.update(visible=bool(pend)), card_text,
                gr.update(visible=is_q), gr.update(visible=is_q), gr.update(visible=is_a),
                gr.update(visible=is_a), pend["id"] if pend else None)

    def switch_team(title: str, conversation_id: str | None = None):
        team = team_of(title)
        conversation_id = chat_of(team, conversation_id)
        p, _ = sessions.get(team, conversation_id)
        choices = list(_labels(p))
        agents = ", ".join(f"`@{a}`" for a in p.registry.ids())
        hint = f"Team: **{p.settings.team_title}** · agents {agents} · coordinator `{p.controller.manager_id}`"
        return (gr.update(choices=choices, value=GROUP_LABEL), render(team, GROUP_LABEL, conversation_id), -1, hint,
                *files_view(title, conversation_id))

    def send(text: str, title: str, label: str, conversation_id: str | None = None):
        text = (text or "").strip()
        if not text:
            return ""
        team = team_of(title)
        conversation_id = chat_of(team, conversation_id)
        p, _ = sessions.get(team, conversation_id)
        key = sessions.key(team, conversation_id)
        ch = _labels(p).get(label, DEFAULT_GROUP)
        if not sessions.try_start(team, text, ch, conversation_id):
            gr.Warning("This chat is still working. You can start a separate chat with New chat.")
            return text

        def work():
            try:
                if ch == DEFAULT_GROUP:
                    p.handle_group_message(text)
                else:
                    p.registry.get(ch.split(":", 1)[1]).chat(text)
            except Exception as e:  # show errors in the chat instead of killing the UI
                p.bus.post(ch, "system", f"Error: {type(e).__name__}: {e}", kind=MessageKind.SYSTEM)
                from ..core.runlog import append_run, runs_path
                append_run(runs_path(p.sandbox.root.parent), {
                    "kind": "crash", "goal": text[:500], "success": False, "crashed": True, "subtasks_total": 0,
                    "subtasks_succeeded": 0, "error": f"{type(e).__name__}: {e}", "started": sessions.busy[key],
                    "finished": time.time(), "duration_s": round(time.time() - sessions.busy[key], 2),
                    "human_wait_s": 0.0, "agent_time_s": round(time.time() - sessions.busy[key], 2)})
            finally:
                sessions.finish(team, conversation_id)
                sessions.conversations(team).touch(conversation_id)

        try:
            sessions.conversations(team).touch(conversation_id, text)
            threading.Thread(target=work, daemon=True).start()
        except Exception:
            sessions.finish(team, conversation_id)
            raise
        return ""

    # ---- files tab -------------------------------------------------------------------------
    def all_files(team: str, conversation_id: str | None = None) -> list[str]:
        p, _ = sessions.get(team, chat_of(team, conversation_id))
        return [f"{a}/{rel}" for a in p.registry.ids() for rel, _ in p.sandbox.list_outputs(a)]

    def file_path(team: str, choice: str, conversation_id: str | None = None):
        p, _ = sessions.get(team, chat_of(team, conversation_id))
        if not choice or "/" not in choice:
            return None
        agent, rel = choice.split("/", 1)
        if unsupported_document_extension(rel):
            return None
        try:
            path = p.sandbox.resolve(agent, rel)
        except Exception:
            return None
        return path if path.is_file() else None

    def files_view(title: str, conversation_id: str | None = None):
        files = all_files(team_of(title), conversation_id)
        return (gr.update(choices=files, value=None), gr.update(value="", language=None), "",
                gr.update(value=None, visible=False))

    def show_file(title: str, choice: str, conversation_id: str | None = None):
        path = file_path(team_of(title), choice, conversation_id)
        if path is None:
            return gr.update(value="", language=None), "", gr.update(value=None, visible=False)
        try:
            text = path.read_text(encoding="utf-8")[:200_000]
        except UnicodeDecodeError:
            text = "(binary file: use Download)"
        size = path.stat().st_size
        info = f"<span class='note'>{html.escape(str(path))} · {max(1, round(size / 1024))} KB</span>"
        if path.suffix.lower() in (".html", ".htm"):   # HTML the human asked for / approved: open it
            info = (f"<a href='/gradio_api/file={html.escape(str(path))}' target='_blank'>"
                    f"Open {html.escape(path.name)} in a new browser tab</a><br>{info}")
        return (gr.update(value=text, language=_CODE_LANG.get(path.suffix.lower())),
                info, gr.update(value=str(path), visible=True))

    def do_export(title: str, conversation_id: str | None = None):
        from ..export import export_team
        name = team_of(title)
        p, _ = sessions.get(name, chat_of(name, conversation_id))
        folder, zip_path = export_team(p.settings)
        msg = (f"<span class='note'>Saved the full dialogue, every agent's files and memory to "
               f"<code>{html.escape(str(folder))}</code></span>")
        return gr.update(value=str(zip_path), visible=True), msg

    def progress_view(title: str, selected_run: str, selected_task: str | None, conversation_id: str | None = None):
        name = team_of(title)
        conversation_id = chat_of(name, conversation_id)
        p, human = sessions.get(name, conversation_id)
        runs = dashboard.catalog(p, sessions.active.get(sessions.key(name, conversation_id)))
        run_choices = dashboard.choices(runs, progress=True)
        selected_run = selected_run if selected_run in {v for _, v in run_choices} else dashboard.LATEST
        run = dashboard.resolve(runs, selected_run)
        summary, rows, tasks = dashboard.progress_data(p, run, human.pending)
        task_choices = [(f"{t['label']} · {t.get('assignee', '?')} · {t.get('goal', '')[:70]}", t["id"])
                        for t in tasks]
        ids = [t["id"] for t in tasks]
        if selected_task not in ids:
            selected_task = next((t["id"] for t in tasks
                                  if t.get("display_status") in ("running", "waiting_human")),
                                 ids[0] if ids else None)
        details, logs = dashboard.task_details(p, run, tasks, selected_task, human.pending)
        return (gr.update(choices=run_choices, value=selected_run), summary, rows,
                gr.update(choices=task_choices, value=selected_task), details, logs, ids)

    def selected_details(title: str, selected_run: str, selected_task: str | None, conversation_id: str | None = None):
        name = team_of(title)
        conversation_id = chat_of(name, conversation_id)
        p, human = sessions.get(name, conversation_id)
        run = dashboard.resolve(dashboard.catalog(p, sessions.active.get(sessions.key(name, conversation_id))), selected_run)
        _, _, tasks = dashboard.progress_data(p, run, human.pending)
        return dashboard.task_details(p, run, tasks, selected_task, human.pending)

    def results_view(title: str, selected_run: str, selected_agent: str, last_memory: str | None,
                     conversation_id: str | None = None):
        name = team_of(title)
        conversation_id = chat_of(name, conversation_id)
        p, _ = sessions.get(name, conversation_id)
        runs = dashboard.catalog(p, sessions.active.get(sessions.key(name, conversation_id)))
        run_choices = dashboard.choices(runs)
        selected_run = selected_run if selected_run in {v for _, v in run_choices} else dashboard.ALL
        agent_choices = [("All agents", dashboard.ALL)] + [(a, a) for a in p.registry.ids()]
        selected_agent = selected_agent if selected_agent in {v for _, v in agent_choices} else dashboard.ALL
        overview, history = dashboard.results_view(p, runs, selected_run)
        memory = dashboard.memory_view(p, selected_run, selected_agent)
        paths = (f"<p class='note'>Execution backend: {dashboard.esc(p.settings.sandbox.backend)}. "
                 "Files move between agents only when explicitly shared.</p><ul>")
        for agent in p.registry.all():
            paths += (f"<li><strong>{dashboard.esc(agent.id)}</strong>: "
                      f"<code>{dashboard.esc(agent.memory.path)}</code></li>")
        paths += "</ul>"
        return (gr.update(choices=run_choices, value=selected_run), overview, history,
                memory if memory != last_memory else gr.update(), paths, memory,
                gr.update(choices=agent_choices, value=selected_agent))

    theme = gr.themes.Base(primary_hue="blue", neutral_hue="slate", radius_size="md",
                           font=["Inter", "-apple-system", "Segoe UI", "Helvetica", "sans-serif"])
    with gr.Blocks(title="Multi-Agent Collaboration Platform", theme=theme, css=CSS, js=HISTORY_JS) as demo:
        with gr.Row(elem_id="header"):
            with gr.Column(scale=5):
                gr.Markdown("## Multi-Agent Collaboration Platform\n"
                            "Pick a team, give it a goal in the group chat, or `@agent` to talk to one agent",
                            elem_id="title")
            with gr.Column(scale=1, min_width=200):
                status = gr.HTML(pill("ready", "Ready"), elem_id="status")
        with gr.Row(elem_id="workspace"):
            with gr.Column(scale=1, min_width=210, elem_id="sidebar"):
                team = gr.Dropdown(team_choices(), value=start_team, label="Team", interactive=True)
                new_chat_btn = gr.Button("+ New chat", variant="primary", size="sm")
                conversation = gr.Radio(sessions.choices(start_team), value=start_chat,
                                        label="History", interactive=True, elem_id="chat-history")
                gr.HTML("<div class='side-h'>Channels: group chat or a private DM</div>")
                p0, _ = sessions.get(start_team, start_chat)
                channel = gr.Radio(list(_labels(p0)), value=GROUP_LABEL, show_label=False, container=False,
                                   elem_id="channels")
                with gr.Accordion("Import a team", open=False):
                    gr.HTML("<span class='note'>Upload a test's role file (e.g. 01_role_initialization.md). "
                            "The agents, prompts and coordinator are taken from it; tools are picked per role.</span>")
                    import_file = gr.File(file_types=[".md", ".txt"], type="filepath", show_label=False, height=90)
                    import_name = gr.Textbox(placeholder="Team name (optional)", show_label=False, container=False)
                    import_btn = gr.Button("Create team", size="sm")
            with gr.Column(scale=4, min_width=420, elem_id="main-column"):
                hint = gr.Markdown(f"Team: **{p0.settings.team_title}** · agents "
                                   + ", ".join(f"`@{a}`" for a in p0.registry.ids())
                                   + f" · coordinator `{p0.controller.manager_id}`", elem_classes="note", elem_id="team-hint")
                with gr.Tabs(elem_id="workspace-tabs"):
                    with gr.Tab("Chat", elem_id="chat-panel") as chat_tab:
                        with gr.Column(elem_id="chat-stack"):
                            chat = gr.Chatbot(
                                value=render(start_team, GROUP_LABEL, start_chat), type="messages", height=None,
                                show_label=False, elem_id="conversation",
                                placeholder="<strong>Give your team a goal</strong><br>"
                                            "Ask a question or describe a deliverable.")
                            with gr.Row(elem_id="composer"):
                                box = gr.Textbox(placeholder="Message the team…  (Enter to send)",
                                                 show_label=False, scale=6, container=False,
                                                 lines=1, max_lines=5)
                                send_btn = gr.Button("Send", variant="primary", scale=1, min_width=90)
                    with gr.Tab("Task progress") as progress_tab:
                        progress_run = gr.Dropdown([("Latest run", dashboard.LATEST)],
                                                   value=dashboard.LATEST, label="Run", interactive=True)
                        progress_summary = gr.HTML()
                        task_table = gr.Dataframe(
                            headers=["Task", "Owner", "Status", "Dependencies", "Elapsed", "Retries"],
                            value=[], type="array", datatype="str", interactive=False, wrap=True,
                            label="Tasks · select a row for details", max_height=320)
                        task_pick = gr.Dropdown([], label="Task details", interactive=True)
                        task_detail = gr.HTML()
                        with gr.Accordion("Tool activity", open=False):
                            tool_log = gr.Code(value="", language=None, lines=8, interactive=False,
                                               label="Recorded tools, outcomes and elapsed time")
                    with gr.Tab("Files") as files_tab:
                        gr.HTML("<span class='note'>Files from this chat, by agent. HTML pages and "
                                "apps open in a new browser tab.</span>")
                        with gr.Row():
                            file_pick = gr.Dropdown([], label="File", scale=5, interactive=True)
                            refresh_files = gr.Button("Refresh", scale=1, min_width=90)
                        file_info = gr.HTML()
                        file_view = gr.Code(label="Preview", lines=18, interactive=False)
                        file_dl = gr.DownloadButton("Download file", visible=False)
                        with gr.Row():
                            export_btn = gr.Button("Export this chat (dialogue, files, memory, metrics)")
                            export_dl = gr.DownloadButton("Download export (.zip)", visible=False)
                        export_info = gr.HTML()
                    with gr.Tab("Results") as results_tab:
                        result_run = gr.Dropdown([("All runs", dashboard.ALL)], value=dashboard.ALL,
                                                 label="Run scope", interactive=True)
                        with gr.Tabs():
                            with gr.Tab("Overview"):
                                overview_view = gr.HTML()
                            with gr.Tab("Execution history"):
                                history_view = gr.Dataframe(
                                    headers=["Run", "Type", "Request", "Result", "Subtasks", "Wall (s)",
                                             "Agents (s)", "Waiting (s)", "Tokens", "Error"],
                                    value=[], type="array", datatype="str", interactive=False, wrap=True,
                                    max_height=500, label="Recorded requests")
                            with gr.Tab("Agent memory"):
                                memory_agent = gr.Dropdown(
                                    [("All agents", dashboard.ALL)] + [(a, a) for a in p0.registry.ids()],
                                    value=dashboard.ALL, label="Agent", interactive=True)
                                memory_view = gr.HTML()
                                with gr.Accordion("Storage and isolation", open=False):
                                    memory_paths = gr.HTML()
                with gr.Column(visible=False, elem_id="hitl") as card:
                    card_text = gr.Markdown(elem_id="hitl-text")
                    with gr.Row():
                        answer = gr.Textbox(placeholder="Type your answer…", show_label=False,
                                            visible=False, scale=5, container=False)
                        answer_btn = gr.Button("Send answer", visible=False, scale=1)
                    with gr.Row():
                        yes_btn = gr.Button("Approve", visible=False, variant="primary")
                        no_btn = gr.Button("Deny", visible=False, variant="stop")
        last_len = gr.State(-1)
        pend_id = gr.State(None)
        active_view = gr.State("chat")
        task_ids = gr.State([])
        last_memory = gr.State(None)
        last_history = gr.State(sessions.choices(start_team))
        active_chat = gr.State(start_chat)   # server-side selection, independent for every browser session

        def answer_fn(title, t, rid, conversation_id=None):
            name = team_of(title)
            sessions.get(name, chat_of(name, conversation_id))[1].respond(t, rid)
            return ""

        def decide(title, ok, rid, conversation_id=None):
            name = team_of(title)
            sessions.get(name, chat_of(name, conversation_id))[1].respond(ok, rid)

        def approve(title, rid, conversation_id=None):
            decide(title, True, rid, conversation_id)

        def deny(title, rid, conversation_id=None):
            decide(title, False, rid, conversation_id)

        outs = [chat, last_len, status, card, card_text, answer, answer_btn, yes_btn, no_btn, pend_id]
        progress_outs = [progress_run, progress_summary, task_table, task_pick, task_detail, tool_log, task_ids]
        result_outs = [result_run, overview_view, history_view, memory_view, memory_paths, last_memory, memory_agent]
        timer = gr.Timer(1.0)
        timer.tick(refresh, [team, channel, last_len, active_chat], outs, concurrency_id="chat-view")

        def poll_progress(title, run, task, view, conversation_id=None):
            return progress_view(title, run, task, conversation_id) if view == "progress" else (gr.update(),) * len(progress_outs)

        def poll_results(title, run, agent, previous, view, conversation_id=None):
            return results_view(title, run, agent, previous, conversation_id) if view == "results" else (gr.update(),) * len(result_outs)

        def history_view(title, previous):
            choices = sessions.choices(team_of(title))
            return (gr.update(choices=choices) if choices != previous else gr.update(), choices)

        timer.tick(history_view, [team, last_history], [conversation, last_history])
        timer.tick(poll_progress, [team, progress_run, task_pick, active_view, active_chat], progress_outs,
                   concurrency_id="chat-view")
        timer.tick(poll_results, [team, result_run, memory_agent, last_memory, active_view, active_chat], result_outs,
                   concurrency_id="chat-view")
        chat_tab.select(lambda: "chat", None, active_view)
        files_tab.select(lambda: "files", None, active_view)
        progress_tab.select(lambda: "progress", None, active_view).then(
            progress_view, [team, progress_run, task_pick, active_chat], progress_outs, concurrency_id="chat-view")
        results_tab.select(lambda: "results", None, active_view).then(
            results_view, [team, result_run, memory_agent, last_memory, active_chat], result_outs,
            concurrency_id="chat-view")
        progress_run.input(progress_view, [team, progress_run, task_pick, active_chat], progress_outs,
                           concurrency_id="chat-view")
        task_pick.input(selected_details, [team, progress_run, task_pick, active_chat], [task_detail, tool_log],
                        concurrency_id="chat-view")
        result_run.input(results_view, [team, result_run, memory_agent, last_memory, active_chat], result_outs,
                         concurrency_id="chat-view")
        memory_agent.input(results_view, [team, result_run, memory_agent, last_memory, active_chat], result_outs,
                           concurrency_id="chat-view")

        def select_task(ids, event: gr.SelectData):
            index = event.index[0] if isinstance(event.index, (tuple, list)) else event.index
            return ids[index] if isinstance(index, int) and 0 <= index < len(ids) else gr.update()

        task_table.select(select_task, [task_ids], [task_pick]).then(
            selected_details, [team, progress_run, task_pick, active_chat], [task_detail, tool_log],
            concurrency_id="chat-view")

        selection_outs = [conversation, channel, chat, last_len, hint, file_pick, file_view, file_info, file_dl,
                          box, export_dl, export_info, *outs[2:], *progress_outs, *result_outs, last_history, active_chat]

        def select_conversation(title, conversation_id=None):
            name = team_of(title)
            conversation_id = chat_of(name, conversation_id)
            choices = sessions.choices(name)
            live = list(refresh(title, GROUP_LABEL, -1, conversation_id))
            live[5] = dict(live[5], value="")   # never carry an answer or draft into another chat
            return (gr.update(choices=choices, value=conversation_id), *switch_team(title, conversation_id),
                    "", gr.update(value=None, visible=False), "", *live[2:],
                    *progress_view(title, dashboard.LATEST, None, conversation_id),
                    *results_view(title, dashboard.ALL, dashboard.ALL, None, conversation_id), choices, conversation_id)

        def new_conversation(title):
            name = team_of(title)
            conversation_id = sessions.create(name)
            values = select_conversation(title, conversation_id)
            gr.Info("New chat started. Previous chats are kept in History.")
            return values

        def open_latest_chat(title):
            return select_conversation(title)

        conversation.input(select_conversation, [team, conversation], selection_outs, concurrency_id="chat-view")
        team.change(open_latest_chat, [team], selection_outs, concurrency_id="chat-view")
        demo.load(open_latest_chat, [team], selection_outs, concurrency_id="chat-view")
        new_chat_btn.click(new_conversation, [team], selection_outs, concurrency_id="chat-view")
        # Gradio's built-in clear only clears its browser value. Starting a real chat prevents old
        # server messages from reappearing on the next timer tick, while preserving their history.
        chat.clear(new_conversation, [team], selection_outs, concurrency_id="chat-view")
        channel.change(lambda title, label, cid: (render(team_of(title), label, cid), -1),
                       [team, channel, active_chat], [chat, last_len], concurrency_id="chat-view")
        box.submit(send, [box, team, channel, active_chat], [box])
        send_btn.click(send, [box, team, channel, active_chat], [box])
        answer_btn.click(answer_fn, [team, answer, pend_id, active_chat], [answer])
        answer.submit(answer_fn, [team, answer, pend_id, active_chat], [answer])
        yes_btn.click(approve, [team, pend_id, active_chat], None)
        no_btn.click(deny, [team, pend_id, active_chat], None)
        files_tab.select(files_view, [team, active_chat], [file_pick, file_view, file_info, file_dl],
                         concurrency_id="chat-view")
        refresh_files.click(files_view, [team, active_chat], [file_pick, file_view, file_info, file_dl],
                            concurrency_id="chat-view")
        file_pick.change(show_file, [team, file_pick, active_chat], [file_view, file_info, file_dl],
                         concurrency_id="chat-view")
        export_btn.click(do_export, [team, active_chat], [export_dl, export_info])
        def do_import(path, name):
            from ..teams import import_team, optional_llm
            if not path:
                gr.Warning("Choose the role file first.")
                return gr.update(), None, ""
            try:
                t, _ = import_team(path, name=(name or "").strip() or None, llm=optional_llm())
            except Exception as e:
                gr.Warning(f"Import failed: {e}")
                return gr.update(), path, name
            names.add(t["name"])
            gr.Info(f"Created team '{t['name']}' with {len(t['agents'])} agents (coordinator {t['coordinator']}).")
            return gr.update(choices=team_choices(), value=t["name"]), None, ""

        import_btn.click(do_import, [import_file, import_name], [team, import_file, import_name])
    return demo


def launch(port: int = 7860, share: bool = False, team: str | None = None) -> None:
    from ..settings import load_settings

    sessions = TeamSessions()
    runtime = load_settings().runtime_path          # every team's folders live under runtime/
    build_ui(sessions, start_team=team or "general").launch(
        server_name="127.0.0.1", server_port=port, share=share, inbrowser=True, show_api=False,
        allowed_paths=[str(runtime)])                # lets the Files tab download outputs and open HTML
