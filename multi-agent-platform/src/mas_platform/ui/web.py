"""Minimal web UI: `mas ui` -> http://127.0.0.1:7860

- Team picker: the general team or a scenario team (software, newsroom, fund); each has its own
  chat history, private agent folders and memory.
- Channel picker: the multi-agent + human group chat, or a private DM with one agent.
- Files tab: preview / download what agents produced, open HTML apps and slides; export for grading.
- Results and memory tab: completion rate + execution time, each agent's lessons, its private folder.
- Sidebar: import a team from a test's role file; Files tab: export for grading, start fresh.
- The chat refreshes every second, so you watch agents plan, bid, work and reply live.
- When an agent pauses for you (a clarification question or a permission request),
  a panel appears where you answer, approve or deny.
Agents run in a background thread; the web page only reads the message bus.
"""
from __future__ import annotations

import html
import re
import threading
import time
import uuid
from typing import Any

from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import MessageKind

class WebHuman:
    """HumanInterface for the web UI: an agent's ask()/approve() blocks until the human answers in
    the browser (or the timeout passes: questions get a 'use your judgement' answer, approvals are denied)."""

    def __init__(self, bus: MessageBus | None = None, timeout_s: int = 600):
        self.bus = bus
        self.timeout_s = timeout_s
        self.pending: dict[str, Any] | None = None
        self._one_at_a_time = threading.Lock()   # parallel agents queue up for the human
        self.questions_asked: list[tuple[str, str]] = []
        self.approvals_requested: list[tuple[str, str]] = []
        self.decisions: list[dict[str, Any]] = []
        self.wait_s = 0.0      # total time spent waiting for the human (excluded from agent time)

    def _post(self, channel: str, sender: str, text: str, kind: MessageKind) -> None:
        if self.bus:
            self.bus.post(channel, sender, text, kind=kind)

    def _wait(self, kind: str, agent_id: str, text: str, channel: str) -> Any:
        with self._one_at_a_time:
            item = {"id": uuid.uuid4().hex, "kind": kind, "agent": agent_id, "text": text,
                    "channel": channel, "event": threading.Event(), "answer": None}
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
#hitl { border: 1px solid rgba(239,159,39,.7) !important; background: rgba(239,159,39,.08) !important;
        border-radius: 12px !important; padding: 12px 14px !important; }
#hitl-text p { margin: 2px 0; }
.note { font-size: 13px; opacity: .75; }
"""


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
    """One platform (agents, chat history, workspaces, memory) per team, built the first time it's opened."""

    def __init__(self, build: Any = None):
        from ..app import build_platform
        self._build = build or build_platform
        self._lock = threading.Lock()
        self.items: dict[str, tuple[Any, WebHuman]] = {}
        self.busy: dict[str, float | None] = {}

    def get(self, team: str):
        with self._lock:
            if team not in self.items:
                human = WebHuman()
                platform = self._build(human=human, team=team)
                human.bus = platform.bus
                self.items[team] = (platform, human)
                self.busy[team] = None
            return self.items[team]

    def waiting_elsewhere(self, team: str) -> str | None:
        for name, (platform, human) in self.items.items():
            if name != team and human.pending:
                return platform.settings.team_title
        return None


def _labels(p) -> dict[str, str]:
    labels = {GROUP_LABEL: DEFAULT_GROUP}
    for spec in p.settings.agents:
        labels[f"{spec.id}  ·  {spec.role}"] = f"dm:{spec.id}"
    return labels


def _memory_md(p) -> str:
    out = [f"### What each agent has learned ({p.settings.team_title})",
           "<span class='note'>After every task an agent writes a lesson from its success or failure into its own "
           "memory file. Before a new task it pulls in the most similar lessons (TF-IDF search) and their "
           "usefulness score goes up or down depending on whether the task then succeeds.</span>", ""]
    for agent in p.registry.all():
        records = agent.memory.all()
        stats = agent.memory.stats()
        ws = p.sandbox.workspace(agent.id)
        out.append(f"**{agent.id}** ({agent.spec.role}): {stats['lessons']} lessons "
                   f"({stats['from_success']} from successes, {stats['from_failure']} from failures)  \n"
                   f"<span class='note'>memory: `{ws.parent / 'memory.jsonl'}`</span>")
        for r in sorted(records, key=lambda r: r.ts, reverse=True)[:4]:
            mark = "✓" if r.success else "✗"
            out.append(f"- {mark} {html.escape(r.lesson[:260])} <span class='note'>"
                       f"(used {r.uses}x, usefulness {r.usefulness:.2f})</span>")
        out.append("")
    out += ["### Isolation",
            "<span class='note'>Every agent has its own private folder and nobody else can see it. Files only "
            "move between agents when one shares a file (it lands in the other's `inbox/`). "
            f"Code runs inside the owner's folder ({p.settings.sandbox.backend} sandbox): reading or writing outside "
            "it, reading the project's API key, or starting other programs is blocked.</span>", ""]
    for agent_id in p.registry.ids():
        out.append(f"- **{agent_id}**: `{p.sandbox.workspace(agent_id)}`")
    return "\n".join(out)


def build_ui(sessions: TeamSessions, start_team: str = "general"):
    import gradio as gr
    from ..settings import list_teams

    names = {name for name, _ in list_teams()}          # the dropdown's value is the team name
    start_team = start_team if start_team in names else "general"

    def team_choices() -> list[tuple[str, str]]:
        return [(title, name) for name, title in list_teams()]

    def team_of(value: str) -> str:
        return value if value in names else start_team

    def render(team: str, label: str):
        p, _ = sessions.get(team)
        order = p.registry.ids()
        return [_format(m, order) for m in p.bus.history(_labels(p).get(label, DEFAULT_GROUP))[-200:]]

    def pill(cls: str, text: str) -> str:
        return f"<span class='pill {cls}'>{html.escape(text)}</span>"

    def refresh(title: str, label: str, last_len: int):
        team = team_of(title)
        p, human = sessions.get(team)
        msgs = p.bus.history(_labels(p).get(label, DEFAULT_GROUP))
        chat = render(team, label) if len(msgs) != last_len else gr.update()
        pend = human.pending
        since = sessions.busy.get(team)
        if pend:
            status = pill("wait", "Waiting for you")
            verb = "has a question" if pend["kind"] == "ask" else "needs your permission"
            card_text = f"**{pend['agent']} {verb}**\n\n{pend['text']}"
        elif since:
            status = pill("busy", f"Agents working… {time.time() - since:.0f}s")
            card_text = ""
        elif other := sessions.waiting_elsewhere(team):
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

    def switch_team(title: str):
        team = team_of(title)
        p, _ = sessions.get(team)
        choices = list(_labels(p))
        agents = ", ".join(f"`@{a}`" for a in p.registry.ids())
        hint = f"Team: **{p.settings.team_title}** · agents {agents} · coordinator `{p.controller.manager_id}`"
        return (gr.update(choices=choices, value=GROUP_LABEL), render(team, GROUP_LABEL), -1, hint,
                *files_view(title))

    def send(text: str, title: str, label: str):
        text = (text or "").strip()
        if not text:
            return ""
        team = team_of(title)
        p, _ = sessions.get(team)
        if sessions.busy.get(team):
            gr.Warning("This team is still working on your last message.")
            return text
        ch = _labels(p).get(label, DEFAULT_GROUP)

        def work():
            sessions.busy[team] = time.time()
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
                    "subtasks_succeeded": 0, "error": f"{type(e).__name__}: {e}", "started": sessions.busy[team],
                    "finished": time.time(), "duration_s": round(time.time() - sessions.busy[team], 2),
                    "human_wait_s": 0.0, "agent_time_s": round(time.time() - sessions.busy[team], 2)})
            finally:
                sessions.busy[team] = None

        threading.Thread(target=work, daemon=True).start()
        return ""

    # ---- files tab -------------------------------------------------------------------------
    def all_files(team: str) -> list[str]:
        p, _ = sessions.get(team)
        return [f"{a}/{rel}" for a in p.registry.ids() for rel, _ in p.sandbox.list_outputs(a)]

    def file_path(team: str, choice: str):
        p, _ = sessions.get(team)
        if not choice or "/" not in choice:
            return None
        agent, rel = choice.split("/", 1)
        try:
            path = p.sandbox.resolve(agent, rel)
        except Exception:
            return None
        return path if path.is_file() else None

    def files_view(title: str):
        files = all_files(team_of(title))
        return (gr.update(choices=files, value=None), gr.update(value="", language=None), "",
                gr.update(value=None, visible=False))

    def show_file(title: str, choice: str):
        path = file_path(team_of(title), choice)
        if path is None:
            return gr.update(value="", language=None), "", gr.update(value=None, visible=False)
        try:
            text = path.read_text(encoding="utf-8")[:200_000]
        except UnicodeDecodeError:
            text = "(binary file: use Download)"
        link = ""
        if path.suffix.lower() in (".html", ".htm"):
            link = (f"<a href='/gradio_api/file={html.escape(str(path))}' target='_blank'>"
                    f"Open {html.escape(path.name)} in a new browser tab</a>")
        size = path.stat().st_size
        info = f"<span class='note'>{html.escape(str(path))} · {max(1, round(size / 1024))} KB</span>"
        return (gr.update(value=text, language=_CODE_LANG.get(path.suffix.lower())),
                f"{link}<br>{info}" if link else info, gr.update(value=str(path), visible=True))

    def do_export(title: str):
        from ..export import export_team
        p, _ = sessions.get(team_of(title))
        folder, zip_path = export_team(p.settings)
        msg = (f"<span class='note'>Saved the full dialogue, every agent's files and memory to "
               f"<code>{html.escape(str(folder))}</code></span>")
        return gr.update(value=str(zip_path), visible=True), msg

    theme = gr.themes.Base(primary_hue="blue", neutral_hue="slate", radius_size="md",
                           font=["Inter", "-apple-system", "Segoe UI", "Helvetica", "sans-serif"])
    with gr.Blocks(title="Multi-Agent Collaboration Platform", theme=theme, css=CSS) as demo:
        with gr.Row(elem_id="header"):
            with gr.Column(scale=5):
                gr.Markdown("## Multi-Agent Collaboration Platform\n"
                            "Pick a team, give it a goal in the group chat, or `@agent` to talk to one agent",
                            elem_id="title")
            with gr.Column(scale=1, min_width=200):
                status = gr.HTML(pill("ready", "Ready"), elem_id="status")
        with gr.Row():
            with gr.Column(scale=1, min_width=220):
                team = gr.Dropdown(team_choices(), value=start_team, label="Team", interactive=True)
                gr.HTML("<div class='side-h'>Channels: group chat or a private DM</div>")
                p0, _ = sessions.get(start_team)
                channel = gr.Radio(list(_labels(p0)), value=GROUP_LABEL, show_label=False, container=False,
                                   elem_id="channels")
                with gr.Accordion("Import a team", open=False):
                    gr.HTML("<span class='note'>Upload a test's role file (e.g. 01_role_initialization.md). "
                            "The agents, prompts and coordinator are taken from it; tools are picked per role.</span>")
                    import_file = gr.File(file_types=[".md", ".txt"], type="filepath", show_label=False, height=90)
                    import_name = gr.Textbox(placeholder="Team name (optional)", show_label=False, container=False)
                    import_btn = gr.Button("Create team", size="sm")
            with gr.Column(scale=4):
                hint = gr.Markdown(f"Team: **{p0.settings.team_title}** · agents "
                                   + ", ".join(f"`@{a}`" for a in p0.registry.ids())
                                   + f" · coordinator `{p0.controller.manager_id}`", elem_classes="note")
                with gr.Tabs():
                    with gr.Tab("Chat"):
                        chat = gr.Chatbot(type="messages", height=500, show_label=False)
                        with gr.Row():
                            box = gr.Textbox(placeholder="Message the team…  (Enter to send)", show_label=False,
                                             scale=6, container=False)
                            send_btn = gr.Button("Send", variant="primary", scale=1, min_width=90)
                    with gr.Tab("Files") as files_tab:
                        gr.HTML("<span class='note'>Everything the agents produced, by agent. HTML pages and "
                                "apps open in a new browser tab.</span>")
                        with gr.Row():
                            file_pick = gr.Dropdown([], label="File", scale=5, interactive=True)
                            refresh_files = gr.Button("Refresh", scale=1, min_width=90)
                        file_info = gr.HTML()
                        file_view = gr.Code(label="Preview", lines=18, interactive=False)
                        file_dl = gr.DownloadButton("Download file", visible=False)
                        with gr.Row():
                            export_btn = gr.Button("Export for grading (dialogue, files, memory, metrics)")
                            export_dl = gr.DownloadButton("Download export (.zip)", visible=False)
                        export_info = gr.HTML()
                        with gr.Row():
                            fresh_btn = gr.Button("Start fresh…", size="sm", variant="secondary")
                            fresh_yes = gr.Button("Yes: archive this team's chat, runs and files (memory is kept)",
                                                  size="sm", variant="stop", visible=False)
                    with gr.Tab("Results and memory") as memory_tab:
                        memory_view = gr.Markdown()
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

        def answer_fn(title, t, rid):
            sessions.get(team_of(title))[1].respond(t, rid)
            return ""

        def decide(title, ok, rid):
            sessions.get(team_of(title))[1].respond(ok, rid)

        outs = [chat, last_len, status, card, card_text, answer, answer_btn, yes_btn, no_btn, pend_id]
        gr.Timer(1.0).tick(refresh, [team, channel, last_len], outs)
        team.change(switch_team, [team], [channel, chat, last_len, hint, file_pick, file_view, file_info, file_dl])
        channel.change(lambda title, label: (render(team_of(title), label), -1), [team, channel], [chat, last_len])
        box.submit(send, [box, team, channel], [box])
        send_btn.click(send, [box, team, channel], [box])
        answer_btn.click(answer_fn, [team, answer, pend_id], [answer])
        answer.submit(answer_fn, [team, answer, pend_id], [answer])
        yes_btn.click(lambda title, rid: decide(title, True, rid), [team, pend_id], None)
        no_btn.click(lambda title, rid: decide(title, False, rid), [team, pend_id], None)
        files_tab.select(files_view, [team], [file_pick, file_view, file_info, file_dl])
        refresh_files.click(files_view, [team], [file_pick, file_view, file_info, file_dl])
        file_pick.change(show_file, [team, file_pick], [file_view, file_info, file_dl])
        export_btn.click(do_export, [team], [export_dl, export_info])
        def do_import(path, name):
            from ..llm import make_llm_client
            from ..settings import load_settings
            from ..teams import import_team
            if not path:
                gr.Warning("Choose the role file first.")
                return gr.update(), None, ""
            try:
                t, _ = import_team(path, name=(name or "").strip() or None,
                                   llm=make_llm_client(load_settings().llm))
            except Exception as e:
                gr.Warning(f"Import failed: {e}")
                return gr.update(), path, name
            names.add(t["name"])
            gr.Info(f"Created team '{t['name']}' with {len(t['agents'])} agents (coordinator {t['coordinator']}).")
            return gr.update(choices=team_choices(), value=t["name"]), None, ""

        import_btn.click(do_import, [import_file, import_name], [team, import_file, import_name])
        def results_md(value):
            from ..export import team_metrics
            p = sessions.get(team_of(value))[0]
            _, md = team_metrics(p.settings)
            md = md.replace("# Metrics: ", "### Results: ", 1).replace("\n## ", "\n#### ")
            return md + "\n" + _memory_md(p)

        def start_fresh(value):
            from ..export import reset_team
            t = team_of(value)
            if sessions.busy.get(t):
                gr.Warning("This team is still working; wait until it's done.")
                return (gr.update(visible=False), *switch_team(value))
            p, _ = sessions.get(t)
            folder = reset_team(p.settings)
            sessions.items.pop(t, None)    # rebuilt fresh (empty chat) on next use
            gr.Info(f"Fresh start. The previous run was archived to {folder}")
            return (gr.update(visible=False), *switch_team(value))

        memory_tab.select(results_md, [team], [memory_view])
        fresh_btn.click(lambda: gr.update(visible=True), None, [fresh_yes])
        fresh_yes.click(start_fresh, [team],
                        [fresh_yes, channel, chat, last_len, hint, file_pick, file_view, file_info, file_dl])
    return demo


def launch(port: int = 7860, share: bool = False, team: str | None = None) -> None:
    from ..settings import load_settings

    sessions = TeamSessions()
    runtime = load_settings().runtime_path          # every team's folders live under runtime/
    build_ui(sessions, start_team=team or "general").launch(
        server_name="127.0.0.1", server_port=port, share=share, inbrowser=True, show_api=False,
        allowed_paths=[str(runtime)])                # lets the Files tab open agents' HTML in the browser
