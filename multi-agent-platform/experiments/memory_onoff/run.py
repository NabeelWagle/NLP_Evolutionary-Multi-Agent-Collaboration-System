"""Run tasks with memory on and off (see PROTOCOL.md).
python experiments/memory_onoff/run.py --source <final runs' runtime folder> --tasks t02,t05,t07 --repeats 2 --jobs 4"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ANSWER = ("Not specified; choose a simple, cautious option that fits the task, label it as an assumption "
          "and state it in the instructions or the document.")


def jsonl(path):
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def seed_memory(source: Path, team: str, dst: Path) -> dict:
    """Copy the role memory without any lesson learned in this same task."""
    own = {r["run_id"] for r in jsonl(source / "teams" / team / "logs" / "runs.jsonl")}
    info = {}
    for f in sorted((source / "memory" / "roles").glob("*/memory.jsonl")):
        keep, dropped = [], 0
        for r in jsonl(f):
            m = r.get("metadata") or {}
            runs = {m.get("run_id")} | {s.get("run_id") for s in m.get("sources", [])}
            if m.get("team") == team or runs & own:
                dropped += 1
            else:
                keep.append(r)
        out = dst / "memory" / "roles" / f.parent.name / "memory.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep), encoding="utf-8")
        info[f.parent.name] = {"kept": len(keep), "dropped_own_task": dropped}
    return info


def run_job(team: str, arm: str, rep: int, source: str, out: str) -> str:
    from mas_platform.app import build_platform
    from mas_platform.settings import load_settings
    name = f"{team}__{arm}__r{rep}"
    jdir = Path(out) / name
    if (jdir / "job.json").exists():
        return f"{name} already done"
    if jdir.exists():   # keep a stopped attempt, start clean
        jdir.rename(jdir.with_name(f"{name}.stopped-{int(time.time())}"))
    runtime = jdir / "runtime"
    seed = seed_memory(Path(source), team, runtime) if arm == "on" else {}
    goal = next(m["content"] for m in jsonl(Path(source) / "teams" / team / "logs" / "messages.jsonl")
                if m["sender"] == "human")
    s = load_settings(team=team)
    s.runtime.root_dir = str(runtime / "teams" / team)
    s.memory.enabled = arm == "on"
    p = build_platform(settings=s, human_mode="auto_approve")
    p.human.default_answer = ANSWER
    p.sandbox.begin_request(goal)
    t0 = time.time()
    rep_ = p.controller.run_goal(goal)
    msgs = jsonl(runtime / "teams" / team / "logs" / "messages.jsonl")
    rec = [m for m in msgs if (m.get("metadata") or {}).get("event") == "lessons_recalled"]
    job = {"job": name, "task": team, "arm": arm, "rep": rep, "model": s.llm.model, "started": t0,
           "agent_s": round(time.time() - t0, 1), "success": rep_.success, "crashed": rep_.crashed,
           "error": rep_.error, "subtasks": [rep_.subtasks_succeeded, rep_.subtasks_total], "retries": rep_.retries,
           "replanned": rep_.replanned, "usage": p.llm.usage.as_dict(),
           "step_limit_stops": sum(m["content"].startswith("FAILED: Step limit (") for m in msgs),
           "plan_lessons": [x for m in rec if m["metadata"].get("purpose") for x in m["metadata"]["lessons"]],
           "lessons_recalled": sum(len(m["metadata"]["lessons"]) for m in rec), "seed": seed,
           "questions": [q for _, q in p.human.questions_asked], "plan": rep_.plan, "answer": rep_.final_answer}
    llm_down = [m for m in msgs if "not responding" in m["content"] or "LLMError" in m["content"]]
    job["llm_errors"] = len(llm_down)
    (jdir / "job.json").write_text(json.dumps(job, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return (f"{name} success={job['success']} {job['subtasks']} {job['agent_s']}s limit={job['step_limit_stops']} "
            f"calls={job['usage'].get('llm_calls')} recalled={job['lessons_recalled']} llm_errors={job['llm_errors']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--tasks", default="t02,t05,t07")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", default=str(ROOT / "runtime" / "memory_onoff"))
    a = ap.parse_args()
    src = Path(a.source).resolve()
    teams = [next(d.name for d in (src / "teams").iterdir() if d.name.startswith(t + "_")) for t in a.tasks.split(",")]
    # on and off of the same task and repeat start together, so both see the same API load
    specs = [(t, arm, r, str(src), a.out) for r in range(1, a.repeats + 1) for t in teams for arm in ("on", "off")]
    with ProcessPoolExecutor(a.jobs, mp_context=mp.get_context("spawn"), max_tasks_per_child=1) as pool:
        futs = {pool.submit(run_job, *s): s for s in specs}
        for f in as_completed(futs):
            try:
                print(time.strftime("%H:%M"), f.result(), flush=True)
            except Exception as e:
                print(time.strftime("%H:%M"), "ERROR", futs[f][:3], type(e).__name__, e, flush=True)
    print("ALL DONE", flush=True)
