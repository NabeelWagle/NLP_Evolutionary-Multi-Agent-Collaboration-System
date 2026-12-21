"""First plans only, memory on and off, all 10 final tasks (see PROTOCOL.md). Writes plans.json (with the arm)
and plans_blind.json (shuffled, without it)."""
import json, random, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from run import ANSWER, ROOT, jsonl, seed_memory  # noqa: E402


def one(team, arm, rep, src):
    from mas_platform.app import build_platform
    from mas_platform.memory import format_lessons, retrieve_for_planning
    from mas_platform.orchestration.controller import PLAN_LESSONS
    from mas_platform.settings import load_settings
    tmp = Path(tempfile.mkdtemp(prefix="plan_")) / "runtime"
    if arm == "on":
        seed_memory(src, team, tmp)
    goal = next(m["content"] for m in jsonl(src / "teams" / team / "logs" / "messages.jsonl") if m["sender"] == "human")
    s = load_settings(team=team)
    s.runtime.root_dir = str(tmp / "teams" / team)
    s.memory.enabled = arm == "on"
    p = build_platform(settings=s, human_mode="auto_approve")
    c = p.controller
    extra, lessons = "", []
    if arm == "on":
        lessons = retrieve_for_planning(p.registry.get(c.manager_id).memory, goal, k=s.memory.top_k)
        extra = PLAN_LESSONS.format(lessons=format_lessons(lessons))
    plan = p.controller.planner.plan(goal, extra_context=extra)
    if plan.needs_clarification:
        plan = c.planner.plan(goal, extra_context=extra + f"\nQ ({c.manager_id}): {plan.needs_clarification}\nA (human): {ANSWER}")
    return {"task": team, "arm": arm, "rep": rep, "lessons": len(lessons),
            "plan_feedback": sum(r.metadata.get("human_feedback") == "plan" for r in lessons),
            "plan": [x.model_dump() for x in plan.subtasks]}


if __name__ == "__main__":
    src = Path(sys.argv[1]).resolve()
    out = ROOT / "runtime" / "memory_onoff" / "plans"
    out.mkdir(parents=True, exist_ok=True)
    teams = sorted(d.name for d in (src / "teams").iterdir() if d.name[:1] == "t" and d.name[1:3].isdigit())
    jobs = [(t, a, r) for r in (1, 2, 3) for t in teams for a in ("on", "off")]
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(lambda j: one(*j, src), jobs))
    random.SystemRandom().shuffle(res)
    for i, r in enumerate(res, 1):
        r["code"] = f"P{i:02d}"
    (out / "plans.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    (out / "plans_blind.json").write_text(json.dumps([{k: r[k] for k in ("code", "task", "plan")} for r in res], indent=1, ensure_ascii=False))
    print("done", len(res), "one-step fallbacks:", sum(len(r["plan"]) == 1 for r in res))
