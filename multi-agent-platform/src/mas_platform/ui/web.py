"""Bare-minimum web UI: `mas ui` -> http://127.0.0.1:7860

- Channel picker: the multi-agent + human group chat, or a private DM with one agent.
- The chat refreshes every second, so you watch agents plan, bid, work and reply live.
- When an agent pauses for you (a clarification question or a permission request),
  a panel appears where you answer, approve or deny.
Agents run in a background thread; the web page only reads the message bus.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import MessageKind

ICON = {"manager": "🧭", "researcher": "🔎", "coder": "💻", "writer": "✍️", "system": "⚙️"}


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
            item = {"kind": kind, "agent": agent_id, "text": text, "channel": channel,
                    "event": threading.Event(), "answer": None}
            self.pending = item
            item["event"].wait(self.timeout_s)
            self.pending = None
            return item["answer"]

    def respond(self, answer: Any) -> bool:
        """Called by the UI buttons. Returns False if nothing was waiting."""
        item = self.pending
        if item is None:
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


def _format(m) -> dict[str, str]:
    if m.sender == "human":
        return {"role": "user", "content": m.content}
    name = f"{ICON.get(m.sender, '🤖')} **{m.sender}**"
    if m.kind in (MessageKind.SYSTEM, MessageKind.TASK_ASSIGN):   # status lines: small and grey
        text = m.content.replace("\n", "  \n")
        return {"role": "assistant", "content": f"<span style='opacity:.6'>{name}: {text}</span>"}
    return {"role": "assistant", "content": f"{name}: {m.content}"}


def build_ui(platform: Any, human: WebHuman):
    import gradio as gr

    p = platform
    busy = {"on": False, "since": 0.0}
    channels = ["👥 Group chat"] + [f"💬 DM: {a}" for a in p.registry.ids()]

    def channel_id(label: str) -> str:
        return DEFAULT_GROUP if label.startswith("👥") else "dm:" + label.split("DM: ", 1)[1]

    def render(label: str):
        return [_format(m) for m in p.bus.history(channel_id(label))[-200:]]

    def refresh(label: str, last_len: int):
        msgs = p.bus.history(channel_id(label))
        chat = render(label) if len(msgs) != last_len else gr.update()
        pend = human.pending
        if pend:
            what = "asks" if pend["kind"] == "ask" else "wants permission to"
            status = f"### ⏸ `{pend['agent']}` {what}:\n{pend['text']}"
        elif busy["on"]:
            status = f"⏳ Agents working… ({time.time() - busy['since']:.0f}s)"
        else:
            status = "🟢 Ready"
        is_q = bool(pend and pend["kind"] == "ask")
        is_a = bool(pend and pend["kind"] == "approve")
        return (chat, len(msgs), status, gr.update(visible=is_q), gr.update(visible=is_q),
                gr.update(visible=is_a), gr.update(visible=is_a))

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

    with gr.Blocks(title="Multi-Agent Platform") as demo:
        gr.Markdown("## 🤖 Multi-Agent Collaboration Platform\n"
                    "Group chat: type a goal for the team, or `@coder ...` / `@writer ...` for one agent. "
                    "Pick a DM to talk privately with one agent.")
        with gr.Row():
            channel = gr.Radio(channels, value=channels[0], label="Channel", scale=1)
            with gr.Column(scale=4):
                chat = gr.Chatbot(type="messages", height=480, label="Conversation")
                status = gr.Markdown("🟢 Ready")
                with gr.Row():
                    answer = gr.Textbox(label="Your answer", visible=False, scale=4)
                    answer_btn = gr.Button("Send answer", visible=False, scale=1)
                    yes_btn = gr.Button("✅ Approve", visible=False, variant="primary")
                    no_btn = gr.Button("❌ Deny", visible=False, variant="stop")
                with gr.Row():
                    box = gr.Textbox(placeholder="Message…  (Enter to send)", show_label=False, scale=5)
                    send_btn = gr.Button("Send", variant="primary", scale=1)
        last_len = gr.State(-1)

        outs = [chat, last_len, status, answer, answer_btn, yes_btn, no_btn]
        gr.Timer(1.0).tick(refresh, [channel, last_len], outs)
        channel.change(lambda label: (render(label), -1), [channel], [chat, last_len])
        box.submit(send, [box, channel], [box])
        send_btn.click(send, [box, channel], [box])
        answer_btn.click(lambda t: (human.respond(t), "")[1], [answer], [answer])
        answer.submit(lambda t: (human.respond(t), "")[1], [answer], [answer])
        yes_btn.click(lambda: human.respond(True) and None, None, None)
        no_btn.click(lambda: human.respond(False) and None, None, None)
    return demo


def launch(port: int = 7860, share: bool = False) -> None:
    from ..app import build_platform

    human = WebHuman()
    platform = build_platform(human=human)
    human.bus = platform.bus
    build_ui(platform, human).launch(server_name="127.0.0.1", server_port=port, share=share, inbrowser=True)
