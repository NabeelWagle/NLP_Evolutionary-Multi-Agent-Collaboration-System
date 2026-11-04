"""Human-in-the-loop prompts for clarification and critical-tool approval."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable


AskFn = Callable[[str], str]
ApproveFn = Callable[[str, dict], bool]


@dataclass
class HumanGate:
    ask_fn: AskFn
    approve_fn: ApproveFn

    def ask(self, question: str) -> str:
        answer = self.ask_fn(question)
        text = answer.strip() if isinstance(answer, str) else ""
        return text or "No answer given. Make a reasonable assumption and continue."

    def approve(self, tool: str, arguments: dict) -> bool:
        return bool(self.approve_fn(tool, arguments))


def auto_gate() -> HumanGate:
    """Unattended policy for the evaluation harness."""

    def ask(question: str) -> str:
        del question
        return "No human is available. Proceed with the safest reasonable assumption."

    def approve(tool: str, arguments: dict) -> bool:
        del tool, arguments
        return True

    return HumanGate(ask, approve)


def interactive_gate() -> HumanGate:
    def ask(question: str) -> str:
        print(f"\nAgent asks:\n{question}")
        return input("You: ")

    def approve(tool: str, arguments: dict) -> bool:
        preview = json.dumps(arguments, ensure_ascii=False)
        if len(preview) > 400:
            preview = preview[:400] + "..."
        print(f"\nApproval needed for {tool}\n{preview}")
        answer = input("Allow this action? [y/N] ").strip().lower()
        return answer in {"y", "yes"}

    return HumanGate(ask, approve)
