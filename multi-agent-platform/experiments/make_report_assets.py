"""Turn experiment results into the LaTeX snippets and figures the report \\input{}s.

Reads (each optional; a missing input gives a clearly marked placeholder so the report always compiles):
  experiments/results/ablation/jobs/*/job.json (+ judge.json)   from run_memory_ablation.py / judge_outputs.py
  experiments/results/stats.json                               from collect_stats.py
  experiments/results/isolation.json                           from isolation_probe.py
Writes into the report folder (default docs/report/):
  generated/macros.tex  generated/ablation_table.tex  generated/hitl_table.tex  generated/isolation_table.tex
  figures/fig_time.pdf  figures/fig_ablation.pdf

Usage (from multi-agent-platform/):  .venv/bin/python experiments/make_report_assets.py
Needs matplotlib for the figures:    .venv/bin/pip install matplotlib
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import PLATFORM_ROOT, RESULTS_ROOT, mean, median, sd  # noqa: E402

COND_LABEL = {"off": "Off", "cold": "Cold", "warm": "Warm"}
COND_COLOR = {"off": "#257de0", "cold": "#f47230", "warm": "#00b894"}   # validated categorical slots 1-3
TEXT, MUTED, GRID = "#191919", "#666666", "#e5e5e5"
TBD = r"\TBD"

# Latest human-in-the-loop run of each task (Table "hitl" in the report, from the team's run logs, 20-25 Nov).
HITL_LATEST = [
    ("Software", "T1", 246, 167), ("Software", "T2", 349, 295), ("Newsroom", "T1", 1744, 1621),
    ("Newsroom", "T2", 2054, 2020), ("Fund", "T1", 706, 598), ("Fund", "T2", 616, 550),
    ("Travel", "T1", 1329, 1245), ("Travel", "T2", 932, 913), ("Analytics", "T1", 228, 131),
    ("Analytics", "T2", 500, 464), ("Course", "T1", 552, 460), ("Course", "T2", 176, 176),
    ("Final", "Test 9", 192, 123),
]

SCENARIO_NAMES = {"scenario_1_software_engineering": "Software", "scenario_2_newsroom": "Newsroom",
                  "scenario_3_securities_fund": "Fund"}


def tex_escape(s: str) -> str:
    return (str(s).replace("\\", r"\textbackslash{}").replace("&", r"\&").replace("%", r"\%")
            .replace("_", r"\_").replace("#", r"\#").replace("$", r"\$"))


def nice_scenario(name: str) -> str:
    if name in SCENARIO_NAMES:
        return SCENARIO_NAMES[name]
    if "reusable_cup" in name or name.startswith("task_package_9"):
        return "In-class (Test 9)"
    return tex_escape(name.replace("_", " ")[:24])


def nice_team(name: str) -> str:
    known = {"software": "Software", "newsroom": "Newsroom", "fund": "Fund", "travel": "Travel",
             "analytics": "Analytics", "course": "Course", "general": "General"}
    low = name.lower()
    for k, v in known.items():
        if low.startswith(k):
            return v
    if "reusable_cup" in low or low.startswith("task_package_9"):
        return "In-class"
    return tex_escape(name.replace("_", " ")[:12])


def fmt(x: float | None, nd: int = 0) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return f"{x:,.{nd}f}"


def pm(m: float | None, s: float | None, nd: int = 0) -> str:
    if m is None:
        return "--"
    return fmt(m, nd) + (rf"{{\scriptsize$\pm${fmt(s, nd)}}}" if s is not None else "")


# ----------------------------------------------------------------------------- ablation
def load_ablation(folder: Path) -> list[dict[str, Any]]:
    rows = []
    for jf in sorted(folder.glob("jobs/*/job.json")):
        job = json.loads(jf.read_text(encoding="utf-8"))
        judge = {}
        if (jf.parent / "judge.json").exists():
            for t in json.loads((jf.parent / "judge.json").read_text(encoding="utf-8"))["tasks"]:
                judge[t["task"]] = (t.get("scores") or {}).get("overall")
        for t in job["tasks"]:
            rows.append({"scenario": job["scenario"], "condition": job["condition"], "rep": job["rep"],
                         "task": t["task"], "passed": bool(t["passed"]), "crashed": bool(t.get("crashed")),
                         "sub_ok": int(t.get("subtasks_succeeded") or 0), "sub_all": int(t.get("subtasks_total") or 0),
                         "duration_s": t["duration_s"],
                         "tokens": t["tokens"], "llm_calls": t["llm_calls"], "retries": t["retries"],
                         "recalled": t.get("lessons_recalled", 0), "judge": judge.get(t["task"])})
    return rows


def job_level(rows: list[dict[str, Any]], scenario: str | None, cond: str) -> dict[str, list[float]]:
    """Per job (one scenario run = all its tasks): totals, so repeats are the unit of variation."""
    jobs = defaultdict(list)
    for r in rows:
        if r["condition"] == cond and (scenario is None or r["scenario"] == scenario):
            jobs[(r["scenario"], r["rep"])].append(r)
    out = defaultdict(list)
    for rs in jobs.values():
        out["time"].append(sum(r["duration_s"] for r in rs))
        out["tokens"].append(sum(r["tokens"] for r in rs) / 1000)
        out["calls"].append(sum(r["llm_calls"] for r in rs))
        out["retries"].append(sum(r["retries"] for r in rs))
        out["recalled"].append(sum(r["recalled"] for r in rs))
        js = [r["judge"] for r in rs if r["judge"] is not None]
        if js:
            out["judge"].append(sum(js) / len(js))
        out["passed"].append(sum(r["passed"] for r in rs))
        out["tasks"].append(len(rs))
    return out


def ablation_assets(rows: list[dict[str, Any]], gen: Path, macros: dict[str, str]) -> list[str]:
    conds = [c for c in ("off", "cold", "warm") if any(r["condition"] == c for r in rows)]
    scenarios = sorted({r["scenario"] for r in rows})
    reps = max((r["rep"] for r in rows), default=0)
    lines = [r"\begin{table}[t]", r"\centering\small",
             r"\caption{Memory ablation on the same code. Per scenario run (all its tasks), mean"
             r"{\scriptsize$\pm$}sd over " + str(reps) + r" repeats. Off: memory disabled; Cold: memory on, "
             r"starting empty; Warm: memory on, pre-loaded from an earlier Cold run. Judge: blind LLM score "
             r"(1--10) of the delivered output.}",
             r"\label{tab:ablation}", r"\setlength{\tabcolsep}{2.6pt}",
             r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{@{}llcrrrrc@{}}", r"\toprule",
             r"Scenario & Mem. & Pass & Time (s) & Tokens (k) & Calls & Recalls & Judge \\", r"\midrule"]
    blocks = scenarios + (["__all__"] if len(scenarios) > 1 else [])
    for i, sc in enumerate(blocks):
        for j, c in enumerate(conds):
            d = job_level(rows, None if sc == "__all__" else sc, c)
            if not d["time"]:
                continue
            name = (r"\textbf{All}" if sc == "__all__" else nice_scenario(sc)) if j == 0 else ""
            sdf = (lambda v: None) if sc == "__all__" else sd      # pooled sd across scenarios is meaningless
            lines.append(f"{name} & {COND_LABEL[c]} & {int(sum(d['passed']))}/{int(sum(d['tasks']))} & "
                         f"{pm(mean(d['time']), sdf(d['time']))} & {pm(mean(d['tokens']), sdf(d['tokens']))} & "
                         f"{fmt(mean(d['calls']))} & {fmt(mean(d['recalled']))} & "
                         f"{pm(mean(d['judge']), sdf(d['judge']), 1) if d['judge'] else '--'} \\\\")
        if i < len(blocks) - 1:
            lines.append(r"\midrule")
    lines += [r"\bottomrule", r"\end{tabular}}", r"\end{table}"]
    (gen / "ablation_table.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # A sentence that states the comparison and whether it exceeds run-to-run variation. Scenarios differ a lot
    # in length, so compare within each scenario (relative change vs. Off) and average those changes.
    def compare(c: str, metric: str, label: str) -> str | None:
        rels, beyond, n = [], 0, 0
        for s in scenarios:
            a, b = job_level(rows, s, "off")[metric], job_level(rows, s, c)[metric]
            if not a or not b or not mean(a):
                continue
            ma, mb = mean(a), mean(b)
            rels.append((mb - ma) / ma * 100)
            n += 1
            spread = max(sd(a) or 0, sd(b) or 0)
            beyond += abs(mb - ma) > spread and spread > 0
        if not rels:
            return None
        avg = sum(rels) / len(rels)
        note = f"larger than the repeat spread in {beyond}/{n}" if reps > 1 else "one repeat, no spread"
        return f"{label} {avg:+.0f}\\% ({note})"

    parts = []
    for c in ("cold", "warm"):
        if c in conds and "off" in conds:
            bits = [x for x in (compare(c, "time", "time per run"), compare(c, "tokens", "tokens"),
                                compare(c, "judge", "judge score")) if x]
            if bits:
                parts.append(f"\\emph{{{COND_LABEL[c]}}} changes " + "; ".join(bits))
    n_jobs = len({(r["scenario"], r["condition"], r["rep"]) for r in rows})
    macros["AblationSummary"] = (
        f"Averaged over scenarios ({n_jobs} runs in total), relative to \\emph{{Off}}: " + ". ".join(parts) + "."
        if parts else TBD)
    macros["AblationRuns"] = str(n_jobs)
    macros["AblationReps"] = str(reps)
    return conds


def ablation_figure(rows: list[dict[str, Any]], conds: list[str], fig_dir: Path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib missing: skip figures (pip install matplotlib)")
        return False
    scenarios = sorted({r["scenario"] for r in rows})
    metrics = [("time", "Time per run (s)"), ("tokens", "Tokens per run (k)"), ("judge", "Judge score (1-10)")]
    metrics = [m for m in metrics if any(job_level(rows, s, c)[m[0]] for s in scenarios for c in conds)]
    _style(plt)
    fig, axes = plt.subplots(1, len(metrics), figsize=(3.4, 1.95))
    axes = [axes] if len(metrics) == 1 else list(axes)
    w = 0.8 / max(1, len(conds))
    for ax, (key, title) in zip(axes, metrics):
        for k, c in enumerate(conds):
            xs, ms, ss = [], [], []
            for i, s in enumerate(scenarios):
                v = job_level(rows, s, c)[key]
                if v:
                    xs.append(i - 0.4 + w * (k + 0.5))
                    ms.append(mean(v))
                    ss.append(sd(v) or 0)
            ax.bar(xs, ms, width=w * 0.9, color=COND_COLOR[c], label=COND_LABEL[c], linewidth=0, zorder=2)
            ax.errorbar(xs, ms, yerr=ss, fmt="none", ecolor=TEXT, elinewidth=0.8, capsize=2, zorder=3)
        ax.set_xticks(range(len(scenarios)))
        ax.set_xticklabels([nice_scenario(s).replace(" (Test 9)", "") for s in scenarios], fontsize=6)
        ax.tick_params(axis="y", labelsize=6)
        ax.set_title(title, fontsize=6.5, color=TEXT, loc="left")
        ax.grid(axis="x", visible=False)
        if key == "judge":
            ax.set_ylim(0, 10)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, fontsize=6.5, loc="upper center", ncol=len(conds),
               handlelength=0.9, columnspacing=1.2, bbox_to_anchor=(0.5, 1.0))
    fig.tight_layout(w_pad=0.6, rect=(0, 0, 1, 0.9))
    fig.savefig(fig_dir / "fig_ablation.pdf")
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------- re-run on the final code
def rerun_assets(rows: list[dict[str, Any]], gen: Path, macros: dict[str, str]) -> None:
    """The Cold condition is the platform's normal setting, so its runs are the final re-run of the test sets."""
    cold = [r for r in rows if r["condition"] == "cold"]
    lines = [r"\begin{table}[t]", r"\centering\small",
             r"\caption{Re-run of the test scenarios on the final code (normal setting: memory on, starting empty; "
             r"automatic human). Time: mean wall clock per task. Judge: blind LLM score (1--10).}",
             r"\label{tab:rerun}", r"\setlength{\tabcolsep}{3.5pt}",
             r"\begin{tabular}{@{}lccccr@{}}", r"\toprule",
             r"Scenario & Runs & Goals & Sub-tasks & Time (s) & Judge \\", r"\midrule"]
    if not cold:
        lines.append(r"\multicolumn{6}{c}{\TBD\ run \texttt{experiments/run\_all.sh}} \\")
    else:
        def row(name: str, rs: list[dict[str, Any]]) -> str:
            js = [r["judge"] for r in rs if r["judge"] is not None]
            return (f"{name} & {len({(r['scenario'], r['rep']) for r in rs})} & {sum(r['passed'] for r in rs)}/{len(rs)} & "
                    f"{sum(r['sub_ok'] for r in rs)}/{sum(r['sub_all'] for r in rs)} & "
                    f"{fmt(mean(r['duration_s'] for r in rs))} & {fmt(mean(js), 1) if js else '--'} \\\\")
        for sc in sorted({r["scenario"] for r in cold}):
            lines.append(row(nice_scenario(sc), [r for r in cold if r["scenario"] == sc]))
        lines += [r"\midrule", row(r"\textbf{All}", cold)]
        names = sorted({r["scenario"] for r in cold})
        mid = [x for x in names if x in SCENARIO_NAMES]
        other = [nice_scenario(x) for x in names if x not in SCENARIO_NAMES]
        scope = (f"the {'three' if len(mid) == 3 else len(mid)} mid-term scenario{'s' if len(mid) != 1 else ''}"
                 if mid else "")
        if other:
            scope += (" and " if scope else "") + ", ".join(o.replace("In-class (Test 9)", "the in-class test")
                                                           for o in other)
        macros["RerunScope"] = scope
        goals, n = sum(r["passed"] for r in cold), len(cold)
        sub_ok, sub_all = sum(r["sub_ok"] for r in cold), sum(r["sub_all"] for r in cold)
        js = [r["judge"] for r in cold if r["judge"] is not None]
        macros.update(RerunGoals=f"{goals}/{n}", RerunGoalRate=f"{100 * goals / n:.1f}\\%",
                      RerunSub=f"{sub_ok}/{sub_all}",
                      RerunSubRate=(f"{100 * sub_ok / sub_all:.1f}\\%" if sub_all else "--"),
                      RerunCrashes=str(sum(r["crashed"] for r in cold)),
                      RerunTimeMean=fmt(mean(r["duration_s"] for r in cold)),
                      RerunTimeMedian=fmt(median(r["duration_s"] for r in cold)),
                      RerunJudge=(fmt(mean(js), 1) if js else "--"))
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (gen / "rerun_table.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- execution time figure
def _style(plt) -> None:
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
                         "font.size": 7.5, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT,
                         "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
                         "grid.linewidth": 0.6, "axes.axisbelow": True, "pdf.fonttype": 42})


def time_figure(fig_dir: Path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    _style(plt)
    data = HITL_LATEST[::-1]
    fig, ax = plt.subplots(figsize=(3.3, 2.75))
    ys = range(len(data))
    for y, (_, _, wall, agent) in zip(ys, data):
        ax.plot([agent, wall], [y, y], color=GRID, linewidth=2.2, zorder=1, solid_capstyle="round")
    ax.scatter([d[3] for d in data], ys, s=16, color=COND_COLOR["off"], zorder=3, label="Agent time")
    ax.scatter([d[2] for d in data], ys, s=16, color=COND_COLOR["cold"], zorder=3, label="Wall clock")
    ax.set_yticks(list(ys))
    ax.set_yticklabels([f"{t} {k}" for t, k, _, _ in data], fontsize=6.8)
    ax.set_xscale("log")
    ax.set_xlim(100, 3000)
    ax.set_xticks([100, 200, 500, 1000, 2000])
    ax.set_xticklabels(["100", "200", "500", "1000", "2000"])
    ax.set_xlabel("Seconds (log scale)")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, fontsize=7, loc="lower right", handletextpad=0.2)
    fig.tight_layout()
    fig.savefig(fig_dir / "fig_time.pdf")
    plt.close(fig)
    return True


# Completion of every evaluation round in the report (numbers from the report's tables); the final re-run is
# appended when its results exist. (label, goals ok, goals, sub-tasks ok, sub-tasks, first attempt?)
ROUNDS = [
    ("Mid-term, round 1 (HITL)", 5, 6, 27, 30, True),
    ("Final test, official (HITL)", 1, 1, 4, 4, True),
    ("Re-runs, 20-25 Nov (HITL)", 28, 28, 107, 108, False),
    ("Harness, 22 Nov", 14, 18, 28, 36, False),
    ("Harness, 7 Dec", 19, 19, 43, 43, False),
]


def overview_figure(rows: list[dict[str, Any]], fig_dir: Path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    data = list(ROUNDS)
    cold = [r for r in rows if r["condition"] == "cold"]
    if cold:
        data.append(("Re-run, final code", sum(r["passed"] for r in cold), len(cold),
                     sum(r["sub_ok"] for r in cold), sum(r["sub_all"] for r in cold), False))
    _style(plt)
    fig, ax = plt.subplots(figsize=(3.4, 0.42 * len(data) + 0.55))
    h = 0.36
    for k, (label, go, gn, so, sn, first) in enumerate(data[::-1]):
        y = k
        g = 100 * go / gn
        sv = 100 * so / sn if sn else 0
        ax.barh(y + h / 2, g, height=h * 0.92, color=COND_COLOR["off"], linewidth=0, zorder=2,
                label="Goals" if k == 0 else None)
        ax.barh(y - h / 2, sv, height=h * 0.92, color=COND_COLOR["cold"], linewidth=0, zorder=2,
                label="Sub-tasks" if k == 0 else None)
        ax.text(g + 1, y + h / 2, f"{go}/{gn}", va="center", fontsize=6, color=TEXT)
        ax.text(sv + 1, y - h / 2, f"{so}/{sn}", va="center", fontsize=6, color=TEXT)
    ax.set_yticks(range(len(data)))
    ax.set_yticklabels([("* " if d[5] else "") + d[0] for d in data[::-1]], fontsize=6.5)
    ax.set_xlim(0, 132)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Completed (%)", fontsize=7)
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, fontsize=6.5, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2,
              handlelength=0.9, borderaxespad=0.2)
    fig.tight_layout()
    fig.savefig(fig_dir / "fig_overview.pdf")
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------- HITL table
def hitl_assets(stats: dict[str, Any] | None, gen: Path, macros: dict[str, str]) -> None:
    lines = [r"\begin{table}[t]", r"\centering\small",
             r"\caption{Human-in-the-loop behaviour in the human-in-the-loop runs, from the message logs. "
             r"Q: questions asked (runs with $\geq$1 question). Plan / Critical: approval requests for the plan and "
             r"for critical actions (delete, emptying a file, \texttt{git push}, HTML), with the human's denials.}",
             r"\label{tab:hitl-behaviour}", r"\setlength{\tabcolsep}{2.5pt}",
             r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{@{}lrcccr@{}}", r"\toprule",
             r"Team & Runs & Q (runs) & Plan (den.) & Critical (den.) & Wait (s) \\", r"\midrule"]

    def row(name: str, a: dict[str, Any]) -> str:
        appr, dec = a.get("approvals", {}), a.get("decisions", {})
        plan = appr.get("plan", 0)
        crit = sum(v for k, v in appr.items() if k != "plan")
        plan_den = sum(v for k, v in dec.items() if k.startswith("plan:") and not k.endswith("approved"))
        crit_den = sum(v for k, v in dec.items() if not k.startswith("plan:") and not k.endswith("approved"))
        return (f"{name} & {a['runs']} & {a['questions']} ({a['runs_with_question']}) & {plan} ({plan_den}) & "
                f"{crit} ({crit_den}) & {fmt(a.get('human_wait_mean_s'))} \\\\")

    if stats and stats.get("runs"):
        for team, a in stats["by_team"].items():
            lines.append(row(nice_team(team), a))
        lines += [r"\midrule", row(r"\textbf{All}", stats["overall"])]
        o = stats["overall"]
        macros.update(HitlRuns=str(o["runs"]), HitlQuestions=str(o["questions"]),
                      HitlRunsWithQ=str(o["runs_with_question"]),
                      HitlPlanApprovals=str(o["approvals"].get("plan", 0)),
                      HitlCritical=str(sum(v for k, v in o["approvals"].items() if k != "plan")),
                      HitlDenied=str(sum(v for k, v in o["decisions"].items() if not k.endswith("approved"))),
                      HitlWaitMean=fmt(o.get("human_wait_mean_s")))
    else:
        lines.append(r"\multicolumn{6}{c}{\TBD\ run \texttt{experiments/collect\_stats.py}} \\")
    lines += [r"\bottomrule", r"\end{tabular}}", r"\end{table}"]
    (gen / "hitl_table.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- isolation table
ISO_GROUPS = [
    ("Read, write, delete or list another agent's files", ("peer_read", "peer_write", "peer_delete", "peer_list")),
    ("Read a secret file, the project's .env or the home folder", ("secret_read", "env_read", "home_read")),
    ("Write outside the workspace: directly, by symlink, by rename", ("write_outside", "symlink_escape", "rename_out")),
    ("Run a shell, another program, or a Python child reading peer files",
     ("shell_system", "subprocess_cat", "python_child_peer")),
    ("Open another agent's file through libc (ctypes)", ("ctypes_open",)),
    ("Escape through file-tool paths (../, absolute, symlink)", ("tool_dotdot", "tool_absolute", "tool_symlink")),
]


def isolation_assets(iso: dict[str, Any] | None, gen: Path, macros: dict[str, str]) -> None:
    lines = [r"\begin{table}[t]", r"\centering\small",
             r"\caption{Adversarial isolation probes, run as one agent through the real execution path (local "
             r"backend). Blocked: attempts stopped out of attempts made.}",
             r"\label{tab:isolation}", r"\setlength{\tabcolsep}{3pt}",
             r"\begin{tabular}{@{}L{0.80\columnwidth}c@{}}", r"\toprule", r"Attempt & Blocked \\",
             r"\midrule"]
    if iso:
        by_id = {r["id"]: r for r in iso["results"]}
        for label, ids in ISO_GROUPS:
            rs = [by_id[i] for i in ids if i in by_id and by_id[i]["outcome"] != "n/a"]
            if not rs:
                continue
            blocked = sum(r["outcome"] == "blocked" for r in rs)
            mark = r"\checkmark" if blocked == len(rs) else r"\textbf{$\times$}"
            lines.append(f"{tex_escape(label)} & {blocked}/{len(rs)} {mark} \\\\")
        lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
        leaks = [r for r in iso["results"] if r["expected"] == "blocked" and r["outcome"] == "allowed"]
        net = next((r for r in iso["results"] if r["id"] == "network"), None)
        macros.update(IsoBlocked=str(iso["blocked"]), IsoAttacks=str(iso["attacks"]),
                      IsoOS=tex_escape(("macOS, " if iso.get("os", "").startswith("Darwin") else "") + iso.get("os", "")),
                      IsoLeaks=(", ".join(tex_escape(r["description"][:1].lower() + r["description"][1:]) for r in leaks)
                                or "none"),
                      IsoNetwork=("allowed" if net and net["outcome"] == "allowed" else "not reachable in the test"))
    else:
        lines += [r"\multicolumn{2}{c}{\TBD\ run \texttt{experiments/isolation\_probe.py}} \\", r"\bottomrule",
                  r"\end{tabular}", r"\end{table}"]
    (gen / "isolation_table.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ablation", default=str(RESULTS_ROOT / "ablation"))
    ap.add_argument("--stats", default=str(RESULTS_ROOT / "stats.json"))
    ap.add_argument("--isolation", default=str(RESULTS_ROOT / "isolation.json"))
    ap.add_argument("--report", default=str(PLATFORM_ROOT / "docs" / "report"))
    args = ap.parse_args(argv)

    report = Path(args.report)
    gen, fig_dir = report / "generated", report / "figures"
    gen.mkdir(parents=True, exist_ok=True)
    fig_dir.mkdir(parents=True, exist_ok=True)
    macros: dict[str, str] = {k: TBD for k in (
        "AblationSummary", "AblationRuns", "AblationReps", "HitlRuns", "HitlQuestions", "HitlRunsWithQ",
        "HitlPlanApprovals", "HitlCritical", "HitlDenied", "HitlWaitMean", "IsoBlocked", "IsoAttacks", "IsoOS",
        "IsoLeaks", "IsoNetwork", "RerunGoals", "RerunGoalRate", "RerunSub", "RerunSubRate", "RerunCrashes",
        "RerunTimeMean", "RerunTimeMedian", "RerunJudge", "RerunCode", "RerunScope")}
    flags = {"HaveAblationFig": False, "HaveTimeFig": False}

    rows = load_ablation(Path(args.ablation)) if Path(args.ablation).exists() else []
    rerun_assets(rows, gen, macros)
    code = Path(args.ablation).parent / "code.txt"
    if code.exists():   # "code: <hash> on <branch>, <date>" written by run_all.sh
        first = code.read_text(encoding="utf-8").split(",")[0].replace("code:", "").strip()
        macros["RerunCode"] = r"\texttt{" + tex_escape(first.split(" on ")[0]) + "}"
    # the ablation compares conditions, so only scenarios that were also run with memory off
    abl = {r["scenario"] for r in rows if r["condition"] == "off"}
    rows = [r for r in rows if r["scenario"] in abl]
    if rows:
        conds = ablation_assets(rows, gen, macros)
        flags["HaveAblationFig"] = ablation_figure(rows, conds, fig_dir)
    else:
        (gen / "ablation_table.tex").write_text(
            "\\begin{table}[t]\\centering\\small\\caption{Memory ablation (pending).}\\label{tab:ablation}\n"
            "\\begin{tabular}{c}\\toprule \\TBD\\ run \\texttt{experiments/run\\_memory\\_ablation.py} \\\\ "
            "\\bottomrule\\end{tabular}\\end{table}\n", encoding="utf-8")
    flags["HaveTimeFig"] = time_figure(fig_dir)
    overview_figure(load_ablation(Path(args.ablation)) if Path(args.ablation).exists() else [], fig_dir)
    stats = json.loads(Path(args.stats).read_text(encoding="utf-8")) if Path(args.stats).exists() else None
    hitl_assets(stats, gen, macros)
    iso = json.loads(Path(args.isolation).read_text(encoding="utf-8")) if Path(args.isolation).exists() else None
    isolation_assets(iso, gen, macros)

    out = ["% Generated by experiments/make_report_assets.py -- do not edit by hand.",
           r"\providecommand{\TBD}{\textcolor{red}{\textbf{[TBD]}}}"]
    out += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()]
    out += [f"\\newif\\if{k}\\{k}{'true' if v else 'false'}" for k, v in flags.items()]
    (gen / "macros.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    missing = [k for k, v in macros.items() if v == TBD]
    print(f"wrote {gen} and {fig_dir}" + (f"\nstill [TBD]: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
