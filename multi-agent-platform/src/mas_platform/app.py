"""Wires settings, agents, and the controller into one runnable platform."""

from __future__ import annotations

from mas_platform.agents.registry import build_registry, load_roster
from mas_platform.core.events import EventLog
from mas_platform.evaluation.metrics import MetricsLog
from mas_platform.human.approvals import HumanGate, auto_gate, interactive_gate
from mas_platform.llm.client import ChatClient, build_chat_client
from mas_platform.orchestration.controller import Controller
from mas_platform.orchestration.planner import Planner
from mas_platform.orchestration.task_store import TaskStore
from mas_platform.settings import Settings, load_settings


def build_controller(
    settings: Settings | None = None,
    llm: ChatClient | None = None,
    gate: HumanGate | None = None,
    *,
    decompose: bool | None = None,
    human_mode: str | None = None,
    verbose: bool = False,
) -> Controller:
    settings = settings or load_settings()
    roster = load_roster(settings.agents_config)
    if llm is None:
        llm = build_chat_client(settings)
    mode = human_mode or settings.human_mode
    if gate is None:
        gate = auto_gate() if mode == "auto" else interactive_gate()
    events = EventLog(settings.runtime_dir / "events.jsonl")
    registry = build_registry(settings, roster, llm, gate, events, verbose=verbose)
    return Controller(
        roster=roster,
        registry=registry,
        planner=Planner(llm, settings.max_subtasks),
        events=events,
        task_store=TaskStore(settings.runtime_dir / "tasks"),
        metrics=MetricsLog(settings.runtime_dir / "metrics.jsonl"),
        runtime_dir=settings.runtime_dir,
        decompose=settings.decompose if decompose is None else decompose,
        verbose=verbose,
    )
