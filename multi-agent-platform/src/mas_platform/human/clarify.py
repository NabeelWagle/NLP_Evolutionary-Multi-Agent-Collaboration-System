"""Proactive clarification for direct (@agent) and DM requests.

Team goals get an ambiguity check from the planner (`needs_clarification`). Messages sent straight
to one agent skip the planner, so this one cheap LLM call decides whether the agent should pause
and ask the human first.
"""
from __future__ import annotations

from typing import Any

CLARIFY_PROMPT = """You are {agent_id}, an AI agent. A human sent you this request:
\"\"\"{text}\"\"\"
Recent conversation (may contain the missing details):
{history}

Decide whether to PAUSE and ask the human first. Ask when a good, personal result depends on details
only the human knows and the conversation doesn't give them:
- "write a poem for my friend"         -> ask: "What's your friend's name, and what do they like?"
- "push my code to my repo"            -> ask: "Which repository URL should I push to?"
- "write an email to my professor"     -> ask: "What is the email about, and what's the professor's name?"
Do NOT ask for greetings, small talk, factual questions, or clear instructions:
- "what is the capital of France", "write fib.py that prints fib(10)", "summarise notes.md" -> no question.
Return a json object: {{"ask": true/false, "question": "<one short question, or empty>"}}"""


def clarifying_question(llm: Any, agent_id: str, text: str, history: str = "") -> str | None:
    """Return a question to ask the human, or None if the request is clear enough."""
    if len(text.split()) <= 3:  # "hi", "thanks", "run the tests": never worth an extra call
        return None
    try:
        data = llm.chat_json([{"role": "user", "content": CLARIFY_PROMPT.format(
            agent_id=agent_id, text=text[:2000], history=history[-2000:] or "(none)")}],
            temperature=0.0, max_tokens=150)
    except Exception:
        return None
    question = str(data.get("question") or "").strip()
    return question if data.get("ask") in (True, "true", "yes") and question else None
