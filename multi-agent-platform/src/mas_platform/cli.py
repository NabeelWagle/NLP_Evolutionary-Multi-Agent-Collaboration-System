"""Command-line entry point for assigning tasks and reading the agent transcript."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mas_platform.agents.registry import load_roster
from mas_platform.app import build_controller
from mas_platform.core.events import EventLog
from mas_platform.core.schemas import TaskSpec, clip
from mas_platform.evaluation.metrics import save_report, summarize
from mas_platform.evaluation.runner import load_tasks, run_suite
from mas_platform.orchestration.task_store import safe_task_id
from mas_platform.settings import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mas", description="Multi-agent collaboration platform")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Assign a task to the group")
    run_parser.add_argument("instruction", nargs="?", help="Task text. Omit when using --task.")
    run_parser.add_argument("--task", type=Path, help="JSON task file")
    run_parser.add_argument("--auto", action="store_true", help="Approve critical tools and answer questions without prompting")
    run_parser.add_argument("--no-decompose", action="store_true", help="Send the task straight to the coder")

    dm_parser = sub.add_parser("dm", help="Private message to one agent")
    dm_parser.add_argument("agent_id")
    dm_parser.add_argument("instruction")
    dm_parser.add_argument("--auto", action="store_true")

    suite_parser = sub.add_parser("suite", help="Run every JSON task in a directory")
    suite_parser.add_argument("directory", type=Path)
    suite_parser.add_argument("--no-decompose", action="store_true")

    sub.add_parser("agents", help="List the roster")

    transcript_parser = sub.add_parser("transcript", help="Print a chat channel")
    transcript_parser.add_argument("--channel", default="group")

    args = parser.parse_args(argv)
    try:
        if args.command == "agents":
            return _agents()
        if args.command == "transcript":
            return _transcript(args.channel)
        if args.command == "run":
            return _run(args)
        if args.command == "dm":
            return _dm(args)
        if args.command == "suite":
            return _suite(args)
    except (RuntimeError, FileNotFoundError, ValueError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    parser.error(f"unknown command {args.command}")
    return 2


def _agents() -> int:
    settings = load_settings()
    for agent in load_roster(settings.agents_config):
        tools = ", ".join(agent.tools) or "none"
        print(f"{agent.id}\t{agent.role}\t{tools}")
    return 0


def _transcript(channel: str) -> int:
    settings = load_settings()
    events = EventLog(settings.runtime_dir / "events.jsonl").read(channel)
    if not events:
        print("(empty)")
        return 0
    for event in events:
        print(f"{event.ts} {event.channel} {event.sender} {event.kind}: {clip(event.content, 2000)}")
    return 0


def _run(args: argparse.Namespace) -> int:
    task = _task_from_args(args)
    controller = build_controller(
        human_mode="auto" if args.auto else None,
        decompose=False if args.no_decompose else None,
        verbose=True,
    )
    record = controller.run_task(task)
    return _print_record(record)


def _dm(args: argparse.Namespace) -> int:
    controller = build_controller(
        human_mode="auto" if args.auto else None,
        decompose=False,
        verbose=True,
    )
    record = controller.run_direct(args.agent_id, args.instruction, task_id=_new_task_id())
    return _print_record(record)


def _suite(args: argparse.Namespace) -> int:
    settings = load_settings()
    controller = build_controller(
        settings=settings,
        human_mode="auto",
        decompose=False if args.no_decompose else None,
        verbose=True,
    )
    report_path = settings.runtime_dir / "evaluation" / "latest_report.json"
    summary = run_suite(controller, load_tasks(args.directory), report_path)
    print(json.dumps(summary, indent=2))
    print(f"report: {report_path}")
    return 0 if summary["fatal_crashes"] == 0 and summary["goal_completion_rate"] == 1.0 else 1


def _task_from_args(args: argparse.Namespace) -> TaskSpec:
    if args.task:
        data = json.loads(args.task.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "id" not in data:
            data["id"] = args.task.stem
        return TaskSpec.model_validate(data)
    if not args.instruction:
        raise ValueError("Pass a task instruction or --task.")
    return TaskSpec(id=_new_task_id(), instruction=args.instruction)


def _print_record(record) -> int:
    settings = load_settings()
    summary = summarize([record])
    report_path = save_report(settings.runtime_dir / "evaluation" / "latest_report.json", summary)
    print(record.final_output)
    print(
        f"goal_succeeded={record.goal_succeeded} "
        f"elapsed_s={record.elapsed_s:.2f} "
        f"fatal={record.fatal_error}"
    )
    print(f"report: {report_path}")
    return 0 if record.goal_succeeded and not record.fatal_error else 1


def _new_task_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return safe_task_id(f"{stamp}-{uuid.uuid4().hex[:6]}")


if __name__ == "__main__":
    raise SystemExit(main())
