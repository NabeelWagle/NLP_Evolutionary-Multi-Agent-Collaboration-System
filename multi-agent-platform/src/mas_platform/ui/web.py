"""Bare-minimum web UI: `mas ui` -> http://127.0.0.1:7860

- Channel picker: the multi-agent + human group chat, or a private DM with one agent.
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

    def _post(self, channel: str, sender: str, text: str, kind: MessageKind) -> None:
        if self.bus:
            self.bus.post(channel, sender, text, kind=kind)

    def _wait(self, kind: str, agent_id: str, text: str, channel: str) -> Any:
        with self._one_at_a_time:
            item = {"id": uuid.uuid4().hex, "kind": kind, "agent": agent_id, "text": text,
                    "channel": channel, "event": threading.Event(), "answer": None}
            self.pending = item
            item["event"].wait(self.timeout_s)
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


ROLES = {"manager": "plans, assigns", "researcher": "web, notes", "coder": "code, tests, git",
         "writer": "docs, text"}
TAG_COLORS = {"manager": "83,74,183", "researcher": "29,158,117", "coder": "55,138,221",
              "writer": "212,83,126", "system": "136,135,128"}
GROUP_LABEL = "Group chat"
_LEADING_EMOJI = re.compile(r"^[\U0001F000-\U0001FAFF←-⇿⌀-➿⬀-⯿️‍\s]+")
_STATUS_MARKS = ("🙋", "🏁")   # bids and winners: shown as small status lines

CSS = """
footer, .built-with, .api-docs, .settings { display: none !important; }
.gradio-container { max-width: 1120px !important; margin: 0 auto !important; }
#header { border-bottom: 1px solid var(--border-color-primary); padding-bottom: 10px; margin-bottom: 4px; align-items: flex-end; }
#title h2 { margin: 0 0 2px; font-weight: 600; }
#title p { margin: 0; opacity: .75; font-size: 14px; }
#status { text-align: right; }
.pill { display: inline-block; font-size: 13px; padding: 4px 12px; border-radius: 999px; }
.pill { font-weight: 600; border: 1px solid currentColor; }
.pill.ready { background: rgba(99,153,34,.14); color: #5fa02a; }
.pill.busy  { background: rgba(55,138,221,.14); color: #3d8fe0; }
.pill.wait  { background: rgba(239,159,39,.16); color: #d48a1a; }
#side .side-h { font-size: 12px; opacity: .6; margin: 4px 0 2px 4px; }
#channels .wrap { flex-direction: column !important; gap: 4px !important; }
#channels label { width: 100% !important; justify-content: flex-start !important; background: transparent !important;
                  border: 1px solid transparent !important; box-shadow: none !important; padding: 8px 10px !important; }
#channels label:hover { background: rgba(127,127,127,.10) !important; }
#channels label.selected { background: rgba(55,138,221,.14) !important; border-color: rgba(55,138,221,.5) !important; }
#hitl { border: 1px solid rgba(239,159,39,.7) !important; background: rgba(239,159,39,.08) !important;
        border-radius: 12px !important; padding: 12px 14px !important; }
#hitl-text p { margin: 2px 0; }
"""


def _tag(name: str) -> str:
    rgb = TAG_COLORS.get(name, "136,135,128")
    return (f"<span style='font-size:12px;font-weight:600;padding:2px 8px;border-radius:6px;"
            f"background:rgba({rgb},.18);color:rgb({rgb})'>{html.escape(name)}</span>")


def _format(m) -> dict[str, str]:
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
    return {"role": "assistant", "content": f"{_tag(m.sender)}&nbsp; {text}"}


def build_ui(platform: Any, human: WebHuman):
    import gradio as gr

    p = platform
    busy = {"on": False, "since": 0.0}
    labels = {GROUP_LABEL: DEFAULT_GROUP}
    for a in p.registry.ids():
        labels[f"{a}  ·  {ROLES.get(a, 'agent')}"] = f"dm:{a}"
    choices = list(labels)

    def channel_id(label: str) -> str:
        return labels.get(label, DEFAULT_GROUP)

    def render(label: str):
        return [_format(m) for m in p.bus.history(channel_id(label))[-200:]]

    def pill(cls: str, text: str) -> str:
        return f"<span class='pill {cls}'>{html.escape(text)}</span>"

    def refresh(label: str, last_len: int):
        msgs = p.bus.history(channel_id(label))
        chat = render(label) if len(msgs) != last_len else gr.update()
        pend = human.pending
        if pend:
            status = pill("wait", "Waiting for you")
            verb = "has a question" if pend["kind"] == "ask" else "needs your permission"
            card_text = f"**{pend['agent']} {verb}**\n\n{pend['text']}"
        elif busy["on"]:
            status = pill("busy", f"Agents working… {time.time() - busy['since']:.0f}s")
            card_text = ""
        else:
            status = pill("ready", "Ready")
            card_text = ""
        is_q = bool(pend and pend["kind"] == "ask")
        is_a = bool(pend and pend["kind"] == "approve")
        return (chat, len(msgs), status, gr.update(visible=bool(pend)), card_text,
                gr.update(visible=is_q), gr.update(visible=is_q), gr.update(visible=is_a),
                gr.update(visible=is_a), pend["id"] if pend else None)

    def send(text: str, label: str):
        text = (text or "").strip()
        if not text:
            return ""
        if busy["on"]:
            gr.Warning("The agents are still working on your last message.")
            return text
        ch = channel_id(label)

        def work():
            busy.update(on=True, since=time.time())
            try:
                if ch == DEFAULT_GROUP:
                    p.handle_group_message(text)
                else:
                    p.registry.get(ch.split(":", 1)[1]).chat(text)
            except Exception as e:  # show errors in the chat instead of killing the UI
                p.bus.post(ch, "system", f"Error: {type(e).__name__}: {e}", kind=MessageKind.SYSTEM)
            finally:
                busy["on"] = False

        threading.Thread(target=work, daemon=True).start()
        return ""

    theme = gr.themes.Base(primary_hue="blue", neutral_hue="slate", radius_size="md",
                           font=["Inter", "-apple-system", "Segoe UI", "Helvetica", "sans-serif"])
    with gr.Blocks(title="Multi-Agent Collaboration Platform", theme=theme, css=CSS) as demo:
        with gr.Row(elem_id="header"):
            with gr.Column(scale=5):
                gr.Markdown("## Multi-Agent Collaboration Platform\n"
                            "Give the team a goal, or type `@coder`, `@writer`, `@researcher` to talk to one agent",
                            elem_id="title")
            with gr.Column(scale=1, min_width=160):
                status = gr.HTML(pill("ready", "Ready"), elem_id="status")
        with gr.Row():
            with gr.Column(scale=1, min_width=200, elem_id="side"):
                gr.HTML("<div class='side-h'>Channels: group chat or a private DM</div>")
                channel = gr.Radio(choices, value=GROUP_LABEL, show_label=False, container=False,
                                   elem_id="channels")
            with gr.Column(scale=4):
                chat = gr.Chatbot(type="messages", height=520, show_label=False,
                                  )
                with gr.Column(visible=False, elem_id="hitl") as card:
                    card_text = gr.Markdown(elem_id="hitl-text")
                    with gr.Row():
                        answer = gr.Textbox(placeholder="Type your answer…", show_label=False,
                                            visible=False, scale=5, container=False)
                        answer_btn = gr.Button("Send answer", visible=False, scale=1)
                    with gr.Row():
                        yes_btn = gr.Button("Approve", visible=False, variant="primary")
                        no_btn = gr.Button("Deny", visible=False, variant="stop")
                with gr.Row():
                    box = gr.Textbox(placeholder="Message the team…  (Enter to send)", show_label=False,
                                     scale=6, container=False)
                    send_btn = gr.Button("Send", variant="primary", scale=1, min_width=90)
        last_len = gr.State(-1)
        pend_id = gr.State(None)

        outs = [chat, last_len, status, card, card_text, answer, answer_btn, yes_btn, no_btn, pend_id]
        gr.Timer(1.0).tick(refresh, [channel, last_len], outs)
        channel.change(lambda label: (render(label), -1), [channel], [chat, last_len])
        box.submit(send, [box, channel], [box])
        send_btn.click(send, [box, channel], [box])
        answer_btn.click(lambda t, rid: (human.respond(t, rid), "")[1], [answer, pend_id], [answer])
        answer.submit(lambda t, rid: (human.respond(t, rid), "")[1], [answer, pend_id], [answer])
        yes_btn.click(lambda rid: human.respond(True, rid) and None, [pend_id], None)
        no_btn.click(lambda rid: human.respond(False, rid) and None, [pend_id], None)
    return demo


def launch(port: int = 7860, share: bool = False) -> None:
    from ..app import build_platform

    human = WebHuman()
    platform = build_platform(human=human)
    human.bus = platform.bus
    build_ui(platform, human).launch(server_name="127.0.0.1", server_port=port, share=share,
                                     inbrowser=True, show_api=False)
