"""Application bootstrap: build settings, LLM, bus, sandbox, tools, agents, and the controller.

    from mas_platform.app import build_platform
    p = build_platform()                    # interactive (CLI human)
    p = build_platform(human_mode="auto_approve", llm=MockLLMClient(...))   # tests / eval
    report = p.controller.run_goal("Write a haiku about agents to haiku.md")
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .agents import Agent, AgentRegistry
from .core.events import DEFAULT_GROUP, MessageBus
from .core.runlog import record_single, run_clock
from .human import AutoHuman, CLIHuman
from .llm import make_llm_client
from .orchestration import Controller, Planner, Router
from .sandbox import SandboxManager
from .settings import Settings, load_settings
from .tools import ToolGateway, default_tools


@dataclass
class Platform:
    settings: Settings
    llm: Any
    bus: MessageBus
    sandbox: SandboxManager
    gateway: ToolGateway
    registry: AgentRegistry
    router: Router
    controller: Controller
    human: Any

    def handle_group_message(self, text: str):
        """Group chat entry point (multi-agent + human).
        '@agent msg' or a small request -> one agent; a bigger goal -> team plan.
        The recent group conversation is passed along so follow-ups work."""
        from .core.schemas import Task
        self.sandbox.begin_request(text)   # HTML only if this request asks for it (or the human approves it)
        self.learn_from_correction(text)
        history = self.bus.transcript(DEFAULT_GROUP, limit=16, max_chars=600)
        files = self.team_files()
        agent_id, msg = self.router.route(text, history=history)
        if agent_id:
            self.bus.post(DEFAULT_GROUP, "human", text)
            agent = self.registry.get(agent_id)
            context = f"Recent group conversation:\n{history}" if history else ""
            context += files
            clock = run_clock(self.human, self.llm)
            context += agent.clarify(msg, history, DEFAULT_GROUP)
            out = agent.run_task(Task(goal=msg, assignee=agent_id), context=context, channel=DEFAULT_GROUP)
            record_single(self.sandbox.root.parent, "direct", agent_id, msg, out, clock, self.human, self.llm)
            return out
        return self.controller.run_goal(text, context=(history + files).strip())

    def learn_from_correction(self, text: str) -> int:
        """If this message corrects work the team already delivered in this chat ("Please revise ...",
        "... is wrong"), store it as a lesson for every agent of the team. Returns the number of lessons."""
        if not self.settings.memory.enabled:
            return 0
        from .core.runlog import read_runs, runs_path
        from .memory import looks_like_correction, record_human_feedback
        runs = [r for r in read_runs(runs_path(self.sandbox.root.parent)) if r.get("kind") in ("team", "direct")]
        if not runs or not looks_like_correction(text):
            return 0
        agents = [self.registry.get(a) for a in self.registry.ids()]
        try:
            return record_human_feedback([a.memory for a in agents], text, str(runs[-1].get("goal", "")),
                                         "revision", {"run_id": runs[-1].get("run_id"),
                                                      **getattr(agents[0], "origin", {})})
        except Exception as e:   # memory is best effort; never block the request
            print(f"[platform] correction not saved to memory: {e}")
            return 0

    def team_files(self, per_agent: int = 25) -> str:
        """What the team has already produced (so a second task can build on the first one)."""
        lines = []
        for agent_id in self.registry.ids():
            names = []
            for rel, size in self.sandbox.list_outputs(agent_id)[:per_agent]:
                names.append(f"{rel} ({max(1, round(size / 1024))} KB)")
            if names:
                lines.append(f"- {agent_id}: " + ", ".join(names))
        if not lines:
            return ""
        return ("\n\nFiles the team has already produced (each lives in that agent's private workspace; "
                "ask the owner to share or update it):\n" + "\n".join(lines))


def build_platform(settings: Settings | None = None, llm: Any = None, human_mode: str | None = None,
                   human: Any = None, team: str | None = None) -> Platform:
    settings = settings or load_settings(team=team)
    llm = llm or make_llm_client(settings.llm)
    root = settings.runtime_path
    bus = MessageBus(log_path=root / "logs" / "messages.jsonl")
    sandbox = SandboxManager(root, settings=settings.sandbox)
    gateway = ToolGateway(default_tools())

    mode = human_mode or settings.human.mode
    if human is None:
        human = AutoHuman(bus) if mode == "auto_approve" else CLIHuman(bus, settings=settings.human)
    elif getattr(human, "bus", "missing") is None:
        human.bus = bus

    if not settings.agents:
        raise ValueError("No agents configured in configs/agents.yaml")
    team = {s.id: s for s in settings.agents}
    registry = AgentRegistry()
    for spec in settings.agents:
        registry.add(Agent(spec, llm, gateway, sandbox, bus, settings, human=human, team=team))
        bus.join(DEFAULT_GROUP, spec.id)
    bus.join(DEFAULT_GROUP, "human")

    manager_id = next((a for a in (settings.coordinator, "manager") if a and registry.has(a)), registry.ids()[0])
    planner = Planner(llm, registry.roster_text(), registry.ids(), fallback_agent=manager_id)
    controller = Controller(registry, planner, bus, sandbox, root / "checkpoints", llm, manager_id,
                            human=human, settings=settings)
    for agent in registry.all():
        agent.delegate_fn = controller.delegate

    router = Router(registry, llm=llm if settings.orchestration.llm_routing else None, coordinator=manager_id)
    return Platform(settings, llm, bus, sandbox, gateway, registry, router, controller, human)
