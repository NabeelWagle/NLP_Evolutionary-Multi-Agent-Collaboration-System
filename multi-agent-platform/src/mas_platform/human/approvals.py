"""Human-in-the-loop: agents pause to ask for clarification or for permission before critical actions.

Every question/approval is also posted on the message bus so it appears in the chat log.

TODO(Member 2 - LIU Jiayu): richer HITL policy — e.g. confidence-based "should I ask?" checks, a
critical-action policy in configs (which tools/paths always need approval), timeouts with a
safe default, and a Telegram/Gradio front-end implementing HumanInterface.
"""
from __future__ import annotations

from typing import Protocol

from ..core.events import DEFAULT_GROUP, MessageBus
from ..core.schemas import MessageKind


class HumanInterface(Protocol):
    def ask(self, agent_id: str, question: str, channel: str = DEFAULT_GROUP) -> str: ...
    def approve(self, agent_id: str, action: str, channel: str = DEFAULT_GROUP) -> bool: ...


class CLIHuman:
    """Blocks on stdin. Used by the interactive CLI."""

    def __init__(self, bus: MessageBus | None = None, settings=None):
        self.bus = bus
        self.settings = settings  # TODO(Member 2 - LIU Jiayu): use approval_timeout_s

    def _log(self, channel: str, sender: str, text: str, kind: MessageKind) -> None:
        if self.bus:
            self.bus.post(channel, sender, text, kind=kind)

    def ask(self, agent_id: str, question: str, channel: str = DEFAULT_GROUP) -> str:
        self._log(channel, agent_id, question, MessageKind.QUESTION)
        answer = input(f"\n❓ [{agent_id}] asks: {question}\n> ").strip()
        self._log(channel, "human", answer, MessageKind.CHAT)
        return answer or "(no answer — use your best judgement)"

    def approve(self, agent_id: str, action: str, channel: str = DEFAULT_GROUP) -> bool:
        self._log(channel, agent_id, f"Requesting approval: {action}", MessageKind.APPROVAL_REQUEST)
        ans = input(f"\n⚠️  [{agent_id}] wants to: {action}\nApprove? [y/N] ").strip().lower()
        ok = ans in ("y", "yes")
        self._log(channel, "human", "approved" if ok else "denied", MessageKind.CHAT)
        return ok


class AutoHuman:
    """Non-interactive human for the evaluation harness: approves everything and answers
    questions with a fixed instruction (or answers from a per-task dict)."""

    def __init__(self, bus: MessageBus | None = None, approve_all: bool = True,
                 default_answer: str = "No further information is available. Make a reasonable assumption, state it, and continue.",
                 answers: dict[str, str] | None = None):
        self.bus = bus
        self.approve_all = approve_all
        self.default_answer = default_answer
        self.answers = answers or {}
        self.questions_asked: list[tuple[str, str]] = []
        self.approvals_requested: list[tuple[str, str]] = []

    def ask(self, agent_id: str, question: str, channel: str = DEFAULT_GROUP) -> str:
        self.questions_asked.append((agent_id, question))
        if self.bus:
            self.bus.post(channel, agent_id, question, kind=MessageKind.QUESTION)
        for key, ans in self.answers.items():
            if key.lower() in question.lower():
                return ans
        return self.default_answer

    def approve(self, agent_id: str, action: str, channel: str = DEFAULT_GROUP) -> bool:
        self.approvals_requested.append((agent_id, action))
        if self.bus:
            self.bus.post(channel, agent_id, f"Requesting approval: {action}", kind=MessageKind.APPROVAL_REQUEST)
        return self.approve_all
