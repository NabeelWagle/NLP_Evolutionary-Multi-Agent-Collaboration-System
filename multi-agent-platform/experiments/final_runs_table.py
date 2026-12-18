"""Per-run numbers for the final runs of 18 Dec (mid-term set + the 10-task final dataset), read from the logs.

For every request after --since (local time), prints one row: team, chat, run id, kind (team/direct), success,
sub-tasks done/total, retries, re-planned, wall time, human wait, agent time, LLM calls, tokens, plus the
recall lines ("Recalled N lesson(s) ...") posted during that run, summed by origin. No LLM calls.

    python experiments/final_runs_table.py                       # Markdown table on stdout
    python experiments/final_runs_table.py --json out.json       # also write the rows as JSON
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECALL = re.compile(r"Recalled (\d+) lesson\(s\) from memory: (\d+) from earlier tasks or chats, (\d+) from failures, "
                    r"(\d+) from the human's feedback")


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def rows(runtime: Path, since: float) -> list[dict]:
    out = []
    for runs_file in sorted(runtime.glob("teams/*/logs/runs.jsonl")) + sorted(
            runtime.glob("teams/*/conversations/*/logs/runs.jsonl")):
        log_dir = runs_file.parent
        chat = log_dir.parent.name if log_dir.parent.parent.name == "conversations" else "(first chat)"
        team = runs_file.relative_to(runtime).parts[1]
        msgs = _jsonl(log_dir / "messages.jsonl")
        for r in _jsonl(runs_file):
            if (r.get("started") or 0) < since:
                continue
            rec = [0, 0, 0, 0, 0]
            for m in msgs:
                if r["started"] <= m.get("ts", 0) <= r["finished"]:
                    g = RECALL.search(m.get("content") or "")
                    if g:
                        rec[0] += 1
                        for i in range(4):
                            rec[i + 1] += int(g.group(i + 1))
            out.append({
                "team": team, "chat": chat, "run_id": r.get("run_id"), "kind": r.get("kind"),
                "goal": (r.get("goal") or "")[:70].replace("\n", " "),
                "start": dt.datetime.fromtimestamp(r["started"]).strftime("%H:%M"),
                "success": r.get("success"), "done": r.get("subtasks_succeeded"), "total": r.get("subtasks_total"),
                "retries": r.get("retries"), "replanned": r.get("replanned"),
                "wall_s": r.get("duration_s"), "wait_s": r.get("human_wait_s"), "agent_s": r.get("agent_time_s"),
                "llm_calls": r.get("llm_calls"), "tokens": r.get("tokens"),
                "recall_events": rec[0], "recalled": rec[1], "from_earlier": rec[2], "from_failures": rec[3],
                "from_human": rec[4],
            })
    return sorted(out, key=lambda x: x["start"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", default=str(HERE.parent / "runtime"))
    ap.add_argument("--since", default="2026-12-18 19:00")
    ap.add_argument("--json")
    a = ap.parse_args()
    since = dt.datetime.strptime(a.since, "%Y-%m-%d %H:%M").timestamp()
    rs = rows(Path(a.runtime), since)
    cols = ["start", "team", "kind", "success", "done", "total", "retries", "replanned", "wall_s", "wait_s",
            "agent_s", "llm_calls", "tokens", "recalled", "from_earlier", "from_failures", "from_human", "goal"]
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rs:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")
    if a.json:
        Path(a.json).write_text(json.dumps(rs, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
