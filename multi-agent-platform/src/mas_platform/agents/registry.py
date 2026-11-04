"""Loads the agent roster and builds one runner per agent."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from mas_platform.agents.agent import AgentRunner
from mas_platform.core.events import EventLog
from mas_platform.core.schemas import AgentSpec
from mas_platform.human.approvals import HumanGate
from mas_platform.llm.client import ChatClient
from mas_platform.memory.store import JsonMemory
from mas_platform.sandbox.manager import SandboxManager
from mas_platform.settings import Settings
from mas_platform.tools.gateway import build_tool_map


def load_roster(path: Path) -> list[AgentSpec]:
    if not path.exists():
        raise RuntimeError(f"Missing agent roster: {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_agents = loaded.get("agents") if isinstance(loaded, dict) else None
    if not isinstance(raw_agents, list) or not raw_agents:
        raise RuntimeError(f"{path} must list at least one agent")
    return [AgentSpec.model_validate(item) for item in raw_agents]


class AgentRegistry:
    def __init__(self, runners: dict[str, AgentRunner]) -> None:
        self.runners = runners

    def get(self, agent_id: str) -> AgentRunner:
        try:
            return self.runners[agent_id]
        except KeyError:
            raise KeyError(f"no agent named {agent_id}") from None


def build_registry(
    settings: Settings,
    roster: list[AgentSpec],
    llm: ChatClient,
    gate: HumanGate,
    events: EventLog,
    verbose: bool = False,
) -> AgentRegistry:
    tool_map = build_tool_map(settings.python_timeout_s)
    sandboxes = SandboxManager(settings.runtime_dir)
    runners: dict[str, AgentRunner] = {}
    for spec in roster:
        unknown = [name for name in spec.tools if name not in tool_map]
        if unknown:
            print(
                f"warning: {spec.id} lists unknown tools: {', '.join(unknown)}",
                file=sys.stderr,
            )
        allowed = {name: tool_map[name] for name in spec.tools if name in tool_map}
        runners[spec.id] = AgentRunner(
            agent_id=spec.id,
            role=spec.role,
            description=spec.description,
            sandbox=sandboxes.for_agent(spec.id),
            memory=JsonMemory(settings.runtime_dir / "memory" / f"{spec.id}.jsonl"),
            tools=allowed,
            llm=llm,
            gate=gate,
            events=events,
            max_steps=settings.max_agent_steps,
            verbose=verbose,
        )
    return AgentRegistry(runners)
