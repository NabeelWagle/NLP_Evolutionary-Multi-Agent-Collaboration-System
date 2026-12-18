"""Export one team's work for grading: the full dialogue, every agent's output files and memory.

    mas --team lab export               ->  runtime/teams/lab/export/<time>/ + a .zip next to it

Layout of the export folder:
    transcript.md            every message (group chat and DMs) in time order, incl. questions/approvals
    metrics.md / .json       task completion rate, execution time (wall clock and agents only), memory evolution
    team.md                  the team, its roles and tools
    outputs/<agent>/...      copies of each agent's own files (not inbox copies)
    memory/<agent>.md        what each agent has learned (lessons from past tasks)
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from .memory import JsonMemoryStore
from .sandbox import SandboxManager
from .settings import Settings


def _transcript(log: Path) -> str:
    lines = ["# Dialogue history", ""]
    if not log.exists():
        return "\n".join(lines + ["(no messages yet)"])
    current = None
    for raw in log.read_text(encoding="utf-8").splitlines():
        try:
            m = json.loads(raw)
        except json.JSONDecodeError:
            continue
        channel = m.get("channel", "?")
        if channel != current:
            current = channel
            title = "Group chat" if channel.startswith("group:") else f"Private chat with {channel[3:]}"
            lines += ["", f"## {title}", ""]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(m.get("ts", 0)))
        kind = m.get("kind", "chat")
        label = "" if kind in ("chat", "task_result") else f" _({kind})_"
        content = str(m.get("content", "")).strip()
        lines.append(f"**{m.get('sender', '?')}**{label} · {stamp}\n\n{content}\n")
    return "\n".join(lines)


def _memory_path(settings: Settings, agent_id: str) -> Path:
    """The memory file this team's agent uses (per chat, per team, or shared by role; see memory/scope.py)."""
    from .memory import memory_file
    return memory_file(settings.memory.scope, settings.runtime_path / "agents", agent_id)


def team_metrics(settings: Settings) -> tuple[dict, str]:
    """Metrics (completion rate, execution time, memory evolution) for everything this team has run."""
    from .core.runlog import read_runs, runs_path
    from .evaluation.metrics import scenario_metrics, scenario_report_markdown
    root = settings.runtime_path
    runs = read_runs(runs_path(root))
    log = root / "logs" / "messages.jsonl"
    messages = []
    if log.exists():
        for raw in log.read_text(encoding="utf-8").splitlines():
            try:
                messages.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
    memory = {a.id: JsonMemoryStore(a.id, _memory_path(settings, a.id)).all() for a in settings.agents}
    m = scenario_metrics(runs, messages, memory)
    return m, scenario_report_markdown(settings.team_title, m, runs)


def export_team(settings: Settings, out_root: Path | None = None) -> tuple[Path, Path]:
    """Write the export folder and a zip of it. Returns (folder, zip_path)."""
    root = settings.runtime_path
    out_root = out_root or root / "export"
    folder = out_root / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)

    (folder / "transcript.md").write_text(_transcript(root / "logs" / "messages.jsonl"), encoding="utf-8")
    metrics, metrics_md = team_metrics(settings)
    (folder / "metrics.md").write_text(metrics_md, encoding="utf-8")
    (folder / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    team = [f"# {settings.team_title} (`{settings.team}`)", ""]
    if settings.coordinator:
        team.append(f"Coordinator: `{settings.coordinator}`\n")
    for a in settings.agents:
        team += [f"## {a.id} ({a.role})", "", a.description, "", f"Tools: {', '.join(a.tools)}", ""]
    (folder / "team.md").write_text("\n".join(team), encoding="utf-8")

    sandbox = SandboxManager(root, settings.sandbox)
    for a in settings.agents:
        ws = sandbox.workspace(a.id)
        for rel, _size in sandbox.list_outputs(a.id):
            dst = folder / "outputs" / a.id / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ws / rel, dst)
        store = JsonMemoryStore(a.id, _memory_path(settings, a.id))
        records = store.all()
        mem = [f"# Memory of {a.id}", "", f"{len(records)} lessons learned", ""]
        for r in records:
            mem.append(f"- {'success' if r.success else 'failure'}, used {r.uses}x: {r.lesson}  \n"
                       f"  _task: {r.task_goal[:120]}_")
        (folder / "memory").mkdir(exist_ok=True)
        (folder / "memory" / f"{a.id}.md").write_text("\n".join(mem) + "\n", encoding="utf-8")

    zip_path = Path(shutil.make_archive(str(folder), "zip", root_dir=folder))
    return folder, zip_path


def reset_team(settings: Settings, wipe_memory: bool = False) -> Path:
    """Start a clean run (e.g. the official test run): move the team's chat log, run log, checkpoints and
    agent workspaces into <runtime>/archive/<time>/. Memory is kept unless wipe_memory (memory evolution
    across tasks is part of the grading). Returns the archive folder."""
    root = settings.runtime_path
    archive = root / "archive" / time.strftime("%Y%m%d-%H%M%S")
    moves = [root / "logs", root / "checkpoints", root / "export"]
    for a in settings.agents:
        moves.append(root / "agents" / a.id / "workspace")
        if wipe_memory:
            mem = _memory_path(settings, a.id)
            if mem.is_relative_to(root):   # shared (role) memory belongs to every team: never archived here
                moves += [mem, mem.parent / "playbook.md"]
    for src in moves:
        if src.exists():
            dst = archive / src.relative_to(root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
    archive.mkdir(parents=True, exist_ok=True)
    return archive
