"""Minimal CLI.

    mas chat                       # group chat with all agents (type a goal, or "@coder ...")
    mas chat --dm coder            # private 1-on-1 chat with one agent
    mas run "goal text"            # run one goal non-interactively and print the report
    mas agents                     # list agents
    mas eval evaluation/dev_tasks/dev.jsonl [--limit 3] [--no-memory]   # run one JSONL evaluation suite
    mas eval-test-cases ../test_cases [--no-memory]  # run the complete course dataset
    mas trace [run_id|last]        # Markdown timeline of a run (for reports)
    mas ui [--port 7860]           # minimal web UI (group chat, DMs, approvals)
    mas teams                      # list teams (general + the teams you imported)
    mas import-team <role_file.md|scenario_folder> [--name X]   # new team from a test's role file
    mas --team lab export          # dialogue + outputs + memory + metrics of a team, for grading
    mas --team lab metrics         # task completion rate + execution time so far
    mas --team lab reset           # archive chat/runs/files before an official run (memory kept)
    (any command takes --team <name>; each team has its own history, workspaces and memory)

Inside chat: /dm <agent>, /group, /agents, /quit
"""
from __future__ import annotations

import argparse
import json
import sys

from .app import build_platform
from .settings import load_settings
from .core.schemas import Message, MessageKind

COLORS = {"human": "\033[96m", "system": "\033[90m"}
RESET = "\033[0m"


def _printer(msg: Message) -> None:
    if msg.sender == "human":
        return
    dim = msg.kind in (MessageKind.SYSTEM, MessageKind.TASK_ASSIGN)
    color = "\033[90m" if dim else "\033[93m"
    text = msg.content if len(msg.content) < 1500 else msg.content[:1500] + " ..."
    print(f"{color}[{msg.channel}] {msg.sender}: {text}{RESET}")


def cmd_chat(args) -> None:
    p = build_platform(human_mode=args.human, team=args.team)
    p.bus.subscribe("*", _printer)
    dm = args.dm
    print(f"Agents: {', '.join(p.registry.ids())}.  Commands: /dm <agent>, /group, /agents, /quit")
    while True:
        try:
            line = input(f"\n{'dm:' + dm if dm else 'group'}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        if line == "/agents":
            print(p.registry.roster_text())
            continue
        if line == "/group":
            dm = None
            continue
        if line.startswith("/dm"):
            parts = line.split()
            if len(parts) == 2 and p.registry.has(parts[1]):
                dm = parts[1]
            else:
                print("usage: /dm <agent_id>")
            continue
        if dm:
            p.registry.get(dm).chat(line)
        else:
            result = p.handle_group_message(line)
            if hasattr(result, "subtasks_total"):
                print(f"\n✔ run {result.run_id}: success={result.success} "
                      f"({result.subtasks_succeeded}/{result.subtasks_total} sub-tasks) in {result.duration_s:.1f}s")


def cmd_run(args) -> None:
    p = build_platform(human_mode=args.human, team=args.team)
    if not args.quiet:
        p.bus.subscribe("*", _printer)
    report = p.controller.run_goal(args.goal)
    print(json.dumps(report.model_dump(exclude={"tasks"}), indent=2, ensure_ascii=False))


def cmd_agents(args) -> None:
    settings = load_settings(team=args.team)
    if not settings.agents:
        raise ValueError("No agents configured for this team")
    print("\n".join(f"- {a.id} ({a.role}): {a.description}" for a in settings.agents))


def cmd_eval(args) -> None:
    from .evaluation.runner import run_suite
    summary = run_suite(args.tasks_file, limit=args.limit, memory=not args.no_memory,
                        only=args.only, verbose=not args.quiet)
    print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))


def cmd_eval_test_cases(args) -> None:
    from .evaluation.test_cases import run_test_cases
    summary = run_test_cases(args.dataset, memory=not args.no_memory, verbose=not args.quiet,
                             out_dir=args.out, only_scenario=args.only_scenario)
    print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))


def cmd_trace(args) -> None:
    from .core.trace import export_trace
    from .settings import load_settings
    md = export_trace(load_settings(team=args.team).runtime_path, args.run_id)
    if args.out:
        from pathlib import Path
        Path(args.out).write_text(md)
        print(f"wrote {args.out}")
    else:
        print(md)


def cmd_ui(args) -> None:
    try:
        from .ui.web import launch
    except ImportError:
        raise SystemExit('The UI needs gradio:  .venv/bin/pip install -e ".[ui]"')
    launch(port=args.port, share=args.share, team=args.team)


def cmd_export(args) -> None:
    from .export import export_team
    folder, zip_path = export_team(load_settings(team=args.team))
    print(f"Exported to {folder}\nZip: {zip_path}")


def cmd_metrics(args) -> None:
    from .export import team_metrics
    _, md = team_metrics(load_settings(team=args.team))
    print(md)


def cmd_reset(args) -> None:
    from .export import reset_team
    s = load_settings(team=args.team)
    folder = reset_team(s, wipe_memory=args.wipe_memory)
    kept = "memory wiped" if args.wipe_memory else "memory kept"
    print(f"{s.team_title}: fresh start ({kept}). Previous chat, runs and files moved to {folder}")


def cmd_import_team(args) -> None:
    from .teams import import_team, optional_llm
    try:
        team, path = import_team(args.source, name=args.name, force=args.force,
                                 llm=optional_llm())   # LLM only used if the format is unusual
    except (FileExistsError, FileNotFoundError, ValueError) as e:
        raise SystemExit(f"Import failed: {e}")
    print(f"Created team '{team['name']}' ({team['title']}) -> {path}")
    for a in team["agents"]:
        star = "  (coordinator)" if a["id"] == team["coordinator"] else ""
        print(f"  {a['id']:14} {a['role']}{star}\n  {'':14} tools: {', '.join(a['tools'])}")
    print(f"\nStart it:  mas --team {team['name']} ui      (or ./start.sh ui {team['name']})")


def cmd_teams(args) -> None:
    from .settings import list_teams
    for name, title in list_teams():
        print(f"{name:10} {title}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="mas", description="Multi-agent collaboration platform")
    ap.add_argument("--human", choices=["cli", "auto_approve"], default=None,
                    help="How HITL questions/approvals are answered (default from configs/system.yaml)")
    ap.add_argument("--team", default=None,
                    help="which team to use: general (default) or a team you imported (see `mas teams`)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("chat")
    c.add_argument("--dm", default=None, help="agent id for a private chat")
    c.set_defaults(fn=cmd_chat)

    r = sub.add_parser("run")
    r.add_argument("goal")
    r.add_argument("--quiet", action="store_true")
    r.set_defaults(fn=cmd_run)

    a = sub.add_parser("agents")
    a.set_defaults(fn=cmd_agents)

    e = sub.add_parser("eval", help="run an evaluation task file (JSONL)")
    e.add_argument("tasks_file")
    e.add_argument("--limit", type=int, default=None, help="only run the first N tasks")
    e.add_argument("--only", default=None, help="comma-separated task ids to run")
    e.add_argument("--no-memory", action="store_true", help="disable agent memory (ablation)")
    e.add_argument("--quiet", action="store_true")
    e.set_defaults(fn=cmd_eval)

    et = sub.add_parser("eval-test-cases", help="run the complete test_cases dataset and aggregate metrics")
    et.add_argument("dataset", nargs="?", default="../test_cases", help="path to the test_cases folder")
    et.add_argument("--only-scenario", default=None, help="run only one dataset folder")
    et.add_argument("--no-memory", action="store_true", help="disable agent memory (ablation)")
    et.add_argument("--out", default=None, help="output directory (default: evaluation/results/test_cases-<time>)")
    et.add_argument("--quiet", action="store_true")
    et.set_defaults(fn=cmd_eval_test_cases)

    t = sub.add_parser("trace", help="export a run as a Markdown timeline")
    t.add_argument("run_id", nargs="?", default="last")
    t.add_argument("--out", default=None)
    t.set_defaults(fn=cmd_trace)

    u = sub.add_parser("ui", help="minimal web UI")
    u.add_argument("--port", type=int, default=7860)
    u.add_argument("--share", action="store_true", help="temporary public link (careful: anyone with it can use your API key)")
    u.set_defaults(fn=cmd_ui)

    x = sub.add_parser("export", help="save the dialogue, outputs and memory of a team for grading")
    x.set_defaults(fn=cmd_export)

    it = sub.add_parser("import-team", help="create a team from a test's role file (01_role_initialization.md)")
    it.add_argument("source", help="the role .md file, or the scenario folder that contains it")
    it.add_argument("--name", default=None, help="team name (default: from the file's title)")
    it.add_argument("--force", action="store_true", help="overwrite a team with the same name")
    it.set_defaults(fn=cmd_import_team)

    me = sub.add_parser("metrics", help="task completion rate + execution time of a team's runs")
    me.set_defaults(fn=cmd_metrics)

    rs = sub.add_parser("reset", help="archive a team's chat/runs/files for a clean (official) run")
    rs.add_argument("--wipe-memory", action="store_true", help="also archive the agents' memory")
    rs.set_defaults(fn=cmd_reset)

    tm = sub.add_parser("teams", help="list the available teams")
    tm.set_defaults(fn=cmd_teams)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main(sys.argv[1:])
