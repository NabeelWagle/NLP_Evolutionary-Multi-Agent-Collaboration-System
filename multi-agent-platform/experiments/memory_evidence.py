"""Evidence that memory is used across tasks: which lessons each run recalled and where they were learned.

Reads every chat's logs under runtime/ (the `lessons_recalled` events agents post when lessons enter their
prompt, and runs.jsonl) plus the shared role memories, and writes a Markdown summary. No LLM calls.

    python experiments/memory_evidence.py                      # -> experiments/results/memory_evidence.md
    python experiments/memory_evidence.py --runtime path/to/runtime --out evidence.md
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_RUNTIME = HERE.parent / "runtime"


def _jsonl(path: Path) -> list[dict]:
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def collect(runtime: Path) -> tuple[list[dict], dict[str, dict]]:
    """Per run: recall counts. Per role: memory statistics."""
    runs: dict[str, dict] = {}
    for log in sorted(runtime.glob("**/logs/messages.jsonl")):
        if "archive" in log.parts:
            continue
        chat_root = log.parent.parent
        goals = {r.get("run_id"): r for r in _jsonl(log.parent / "runs.jsonl")}
        for m in _jsonl(log):
            meta = m.get("metadata") or {}
            if meta.get("event") != "lessons_recalled":
                continue
            run_id = meta.get("run_id") or "?"
            here = meta.get("here") or {}
            row = runs.setdefault(run_id, {
                "run_id": run_id, "ts": m.get("ts", 0), "team": here.get("team", "?"),
                "chat": here.get("chat", chat_root.name), "goal": str(goals.get(run_id, {}).get("goal", ""))[:70],
                "success": goals.get(run_id, {}).get("success"), "recalls": 0, "other": 0, "failure": 0,
                "human": 0, "origins": defaultdict(int)})
            for item in meta.get("lessons", []):
                row["recalls"] += 1
                # Imported teams log without a chat id, so same_chat is False even for their own earlier steps.
                own_step = not here.get("chat") and item.get("team") == here.get("team")
                row["other"] += int(not item.get("same_chat") and not own_step)
                row["failure"] += int(bool(item.get("from_failure")))
                row["human"] += int(bool(item.get("human_feedback")))
                if not item.get("same_chat"):
                    row["origins"][item.get("team") or "?"] += 1
    roles: dict[str, dict] = {}
    for mem in sorted((runtime / "memory" / "roles").glob("*/memory.jsonl")):
        recs = _jsonl(mem)
        teams = {r.get("metadata", {}).get("team") for r in recs} - {None}
        roles[mem.parent.name] = {
            "lessons": len(recs), "from_failure": sum(not r.get("success", True) for r in recs),
            "human": sum(bool(r.get("metadata", {}).get("human_feedback")) for r in recs),
            "uses": sum(r.get("uses", 0) for r in recs), "helped": sum(r.get("helped", 0) for r in recs),
            "teams": len(teams)}
    return sorted(runs.values(), key=lambda r: r["ts"]), roles


def report(runs: list[dict], roles: dict[str, dict]) -> str:
    lines = ["# Memory evidence", "",
             "Lessons placed in agents' prompts during each run, and where they were learned "
             "(memory scope: role, shared across teams and chats).", "",
             "| # | Team | Run goal | OK | Lessons recalled | from other tasks | from failures | from human feedback | learned in |",
             "|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(runs, 1):
        where = ", ".join(f"{t} ({n})" for t, n in sorted(r["origins"].items())) or "this chat"
        ok = {True: "yes", False: "no"}.get(r["success"], "?")
        lines.append(f"| {i} | {r['team']} | {r['goal'].replace('|', '/')} | {ok} | {r['recalls']} | {r['other']} | "
                     f"{r['failure']} | {r['human']} | {where} |")
    total = sum(r["recalls"] for r in runs)
    other = sum(r["other"] for r in runs)
    lines += ["", f"Runs with recalled lessons: {len(runs)}; lessons recalled: {total}, of which {other} were "
              f"learned in an earlier task or chat.", "", "## Shared memory per role", "",
              "| Role | Lessons | from failures | from human feedback | Teams that wrote to it | Times used (helped) |",
              "|---|---|---|---|---|---|"]
    for role, s in sorted(roles.items()):
        lines.append(f"| {role} | {s['lessons']} | {s['from_failure']} | {s['human']} | {s['teams']} | "
                     f"{s['uses']} ({s['helped']}) |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    ap.add_argument("--out", type=Path, default=HERE / "results" / "memory_evidence.md")
    args = ap.parse_args()
    runs, roles = collect(args.runtime)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report(runs, roles), encoding="utf-8")
    print(f"{len(runs)} runs with recalled lessons, {len(roles)} roles -> {args.out}")


if __name__ == "__main__":
    main()
