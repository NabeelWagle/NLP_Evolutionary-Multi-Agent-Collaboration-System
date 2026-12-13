"""Read-only projections of real run logs, checkpoints, messages and memories for the UI."""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path
from typing import Any

from ..core.runlog import read_runs, runs_path
from ..evaluation.metrics import scenario_metrics

ALL = "all"
LATEST = "latest"


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def read_messages(platform) -> list[dict]:
    path = platform.settings.runtime_path / "logs" / "messages.jsonl"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def checkpoint(platform, run_id: str) -> dict[str, dict]:
    store = platform.controller.current_store
    if store is not None and store.run_id == run_id:
        return store.snapshot()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        return {}
    path = Path(platform.controller.checkpoint_dir) / f"{run_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def catalog(platform, active: dict | None = None) -> list[dict]:
    """Include unfinished checkpoints and a routing/direct request, without counting them as failures."""
    runs = [dict(r, run_id=r.get("run_id") or f"legacy_{i}")
            for i, r in enumerate(read_runs(runs_path(platform.settings.runtime_path)))]
    known = {r["run_id"] for r in runs}
    for path in Path(platform.controller.checkpoint_dir).glob("*.json"):
        if path.stem in known:
            continue
        tasks = checkpoint(platform, path.stem)
        root = next((t for t in tasks.values() if not t.get("parent_id")), None)
        if root is None:
            continue
        children = [t for t in tasks.values() if t.get("parent_id")]
        live = bool(active and root.get("started_at", 0) >= active["started"])
        runs.append({"run_id": path.stem, "goal": root.get("goal", ""), "kind": "team",
                     "started": root.get("started_at") or 0, "finished": root.get("finished_at"),
                     "success": root.get("status") == "succeeded", "live": live,
                     "incomplete": True, "status": "Running" if live else "Interrupted",
                     "subtasks_total": len(children),
                     "subtasks_succeeded": sum(t.get("status") == "succeeded" for t in children)})
    if active and not any(r.get("started", 0) >= active["started"] for r in runs):
        runs.append({"run_id": "__active__", "goal": active["goal"], "started": active["started"],
                     "kind": "dm" if active["channel"].startswith("dm:") else "direct",
                     "live": True, "incomplete": True, "status": "Routing / working"})
    return sorted(runs, key=lambda r: r.get("started", 0))


def choices(runs: list[dict], *, progress: bool = False) -> list[tuple[str, str]]:
    first = ("Latest run", LATEST) if progress else ("All runs", ALL)
    return [first] + [(f"{r['run_id']} · {' '.join(r.get('goal', '').split())[:65]}", r["run_id"])
                      for r in reversed(runs)]


def resolve(runs: list[dict], selected: str) -> dict | None:
    if selected == LATEST:
        return runs[-1] if runs else None
    return next((r for r in runs if r["run_id"] == selected), None)


def _event_tasks(messages: list[dict], run: dict) -> dict[str, dict]:
    tasks: dict[str, dict] = {}
    for m in messages:
        mid, meta = m.get("task_id"), m.get("metadata", {})
        if not mid or m.get("ts", 0) < run.get("started", 0):
            continue
        if run["run_id"] != "__active__" and meta.get("run_id", mid) != run["run_id"]:
            continue
        if meta.get("event") == "task_started" or (
                m.get("kind") == "system" and m.get("content", "").startswith("Starting: ")):
            tasks.setdefault(mid, {"id": mid, "goal": meta.get("goal") or m["content"][10:],
                                  "assignee": m["sender"], "status": "running",
                                  "parent_id": meta.get("parent_id"), "started_at": m["ts"],
                                  "metadata": {"delegated": bool(meta.get("delegated"))}, "depends_on": []})
        if m.get("kind") == "task_result" and mid in tasks:
            tasks[mid].update(status="succeeded" if meta.get("success") else "failed",
                              finished_at=m["ts"], result=m.get("content", ""))
    return tasks


def progress_data(platform, run: dict | None, pending: dict | None = None,
                  now: float | None = None) -> tuple[str, list[list], list[dict]]:
    if run is None:
        return "<p class='empty-note'>Give the team a goal to see its tasks here.</p>", [], []
    now = time.time() if now is None else now
    snapshot = checkpoint(platform, run["run_id"])
    tasks = [dict(t) for t in snapshot.values() if t.get("parent_id")]
    if not snapshot:
        tasks = list(_event_tasks(read_messages(platform), run).values())
    by_id = {t["id"]: t for t in tasks}
    waiting_id = pending.get("task_id") if pending and run.get("live") else None
    rows = []
    for task in tasks:
        status = task.get("status", "pending")
        if run.get("incomplete") and not run.get("live") and status in ("running", "pending", "waiting_human"):
            status = "interrupted"
        if waiting_id == task["id"]:
            status = "waiting_human"
        task["display_status"] = status
        meta = task.get("metadata", {})
        label = meta.get("local_id") or task["id"]
        task["label"] = label
        dependencies = ", ".join(by_id.get(d, {}).get("metadata", {}).get("local_id", d)
                                 for d in task.get("depends_on", [])) or "—"
        if meta.get("delegated"):
            parent = by_id.get(task.get("parent_id"), {})
            dependencies = "Delegated from " + parent.get("metadata", {}).get("local_id", task.get("parent_id", "?"))
        started = task.get("started_at")
        elapsed = f"{max(0, (task.get('finished_at') or now) - started):.0f}s" if started else "—"
        state = {"pending": "Queued", "running": "Running", "waiting_human": "Waiting for you",
                 "succeeded": "Succeeded", "failed": "Failed", "interrupted": "Interrupted"}.get(status, status)
        rows.append([f"{label} · {task.get('goal', '')}", task.get("assignee") or "—",
                     state, dependencies, elapsed, str(max(0, meta.get("attempts", 0) - 1))])
    succeeded = sum(t.get("status") == "succeeded" for t in tasks)
    failed = sum(t.get("status") == "failed" for t in tasks)
    percent = round(100 * succeeded / len(tasks)) if tasks else 0
    state = ("Waiting for you" if pending and run.get("live") else
             run.get("status") or ("Failed" if not run.get("success") else "Succeeded"))
    summary = (f"<div class='run-heading'><strong>{esc(run.get('goal', ''))}</strong>"
               f"<span class='dashboard-badge'>{esc(state)}</span></div>"
               f"<p class='note'>{succeeded} / {len(tasks)} succeeded · {failed} failed · "
               f"<code>{esc(run['run_id'])}</code></p>"
               f"<div class='task-progress' role='progressbar' aria-label='Succeeded subtasks' "
               f"aria-valuenow='{percent}' aria-valuemin='0' aria-valuemax='100'>"
               f"<span style='width:{percent}%'></span></div>")
    if not tasks:
        text = ("The team is planning or waiting for plan approval." if pending else
                "Routing / planning. Tasks will appear as soon as execution starts.") if run.get("live") else (
                "No task checkpoint was recorded for this older request.")
        summary += f"<p class='empty-note'>{text}</p>"
    return summary, rows, tasks


def task_details(platform, run: dict | None, tasks: list[dict], selected: str | None,
                 pending: dict | None = None) -> tuple[str, str]:
    task = next((t for t in tasks if t["id"] == selected), None)
    if task is None:
        return "<p class='empty-note'>Select a task to inspect its result and tool activity.</p>", ""
    details = [f"<strong>{esc(task.get('label', task['id']))} · {esc(task.get('goal', ''))}</strong>"]
    if pending and run and run.get("live") and pending.get("task_id") == task["id"]:
        details.append(f"<p class='waiting-note'>Waiting for you: {esc(pending['text'])}</p>")
    for key in ("error", "result"):
        if task.get(key):
            details.append(f"<p><strong>{key.title()}</strong></p><pre class='task-result'>{esc(task[key])}</pre>")
    if task.get("artifacts"):
        details.append("<p>Outputs: " + ", ".join(f"<code>{esc(p)}</code>" for p in task["artifacts"]) + "</p>")
    logs = []
    for message in read_messages(platform):
        meta = message.get("metadata", {})
        if message.get("task_id") != task["id"] or meta.get("event") not in ("tool_started", "tool_finished"):
            continue
        state = "started" if meta["event"] == "tool_started" else ("OK" if meta.get("ok") else "FAILED")
        stamp = time.strftime("%H:%M:%S", time.localtime(message["ts"]))
        duration = f" · {meta['duration_s']:.2f}s" if "duration_s" in meta else ""
        error = f" · {meta['error']}" if meta.get("error") else ""
        logs.append(f"{stamp} · {meta.get('tool', '?')} · {state}{duration}{error}")
    if not logs:
        for call in task.get("metadata", {}).get("tool_calls", []):
            logs.append(f"{call.get('tool', '?')} · {'OK' if call.get('ok') else 'FAILED'}")
    return "\n".join(details), "\n".join(logs) or "No tool activity has been recorded for this task."


def source_runs(record, task_runs: dict[str, str]) -> set[str]:
    sources = record.metadata.get("sources", []) or [record.metadata]
    found = set()
    for source in sources:
        run_id = source.get("run_id") or task_runs.get(source.get("task_id", ""))
        if run_id:
            found.add(run_id)
    return found


def memory_view(platform, selected: str = ALL, agent_id: str = ALL) -> str:
    task_runs = {}
    for path in Path(platform.controller.checkpoint_dir).glob("*.json"):
        task_runs.update({tid: path.stem for tid in checkpoint(platform, path.stem)})
    runs = read_runs(runs_path(platform.settings.runtime_path))
    task_runs.update({r["run_id"]: r["run_id"] for r in runs if r.get("run_id")})
    sections = []
    for agent in platform.registry.all():
        if agent_id not in (ALL, agent.id):
            continue
        records = sorted(agent.memory.all(), key=lambda r: r.ts, reverse=True)
        records = [r for r in records if selected == ALL or selected in source_runs(r, task_runs)]
        if not records:
            continue
        sections.append(f"<h3>{esc(agent.id)} <span class='note'>· {len(records)} lessons in this scope</span></h3>")
        for record in records:
            sources = source_runs(record, task_runs)
            origin = ", ".join(sorted(sources)) if sources else "Unknown (legacy memory)"
            mark = "Success" if record.success else "Failure"
            sections.append(f"<article class='memory-lesson'><p>{esc(record.lesson)}</p>"
                            f"<p class='note'>{mark} · Used {record.uses} times · "
                            f"Usefulness {record.usefulness:.2f} · Seen {record.seen} times</p>"
                            f"<p class='note'>Source: {esc(origin)} · Task: {esc(record.task_goal)}</p></article>")
    return "\n".join(sections) or "<p class='empty-note'>No lessons in this scope. Older lessons without provenance are available under All runs.</p>"


def results_view(platform, runs: list[dict], selected: str = ALL) -> tuple[str, list[list]]:
    visible = runs if selected == ALL else [r for r in runs if r["run_id"] == selected]
    complete = [r for r in visible if not r.get("incomplete")]
    m = scenario_metrics(complete)
    n = m["tasks"]
    stats = [("Task completion", f"{m['goal_completion_rate']}%" if n else "—",
              f"{m['goals_succeeded']} / {n} completed goals"),
             ("Wall-clock time", f"{m['time_wall_s']['total']:g}s", f"Human waiting: {m['human_wait_s']:g}s"),
             ("Tokens", f"{m['tokens']:,}", f"{m['llm_calls']} model calls")]
    cards = "<div class='metric-cards'>" + "".join(
        f"<div class='metric-card'><span class='note'>{esc(label)}</span>"
        f"<strong>{esc(value)}</strong><span class='note'>{esc(note)}</span></div>"
        for label, value, note in stats) + "</div>"
    cards += (f"<p class='note'>Agent-only time: {m['time_agent_s']['total']:g}s · "
              f"Subtasks: {m['subtasks']} · Retries: {m['retries']} · Replans: {m['replans']} · "
              f"Private DMs: {m['dms']} (excluded from completion rates)</p>")
    if any(r.get("incomplete") for r in visible):
        cards += "<p class='note'>Running or interrupted requests are listed in history; metrics include completed records only.</p>"
    if not visible:
        cards += "<p class='empty-note'>No runs yet. Send a goal in Chat to get started.</p>"
    rows = []
    for r in reversed(visible):
        status = r.get("status") or ("Crashed" if r.get("crashed") else
                                    "Succeeded" if r.get("success") else "Failed")
        rows.append([r["run_id"], r.get("kind", ""), r.get("goal", ""), status,
                     f"{r.get('subtasks_succeeded', 0)}/{r.get('subtasks_total', 0)}",
                     str(r.get("duration_s", "—")), str(r.get("agent_time_s", "—")),
                     str(r.get("human_wait_s", "—")), str(r.get("tokens", "—")),
                     r.get("error") or ""])
    return cards, rows
