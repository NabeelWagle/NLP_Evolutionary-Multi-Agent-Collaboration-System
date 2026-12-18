"""Figures for the 17 Dec evaluation on the final code (official task texts, human in the loop).

R4 numbers (17 Dec) come from each chat's runs.jsonl (runtime/teams/<team>/conversations/<chat>/logs/),
summarised in experiments/test_log_2026-12-17.md; the R4 HITL row counts each task's first attempt.
R1-R3 and harness numbers are copied from docs/performance_report.md (November); their raw logs are not all
in this repository. Run:  python experiments/make_dec17_figures.py --out docs/report/figures
"""
from __future__ import annotations

import argparse
from pathlib import Path

from make_report_assets import COND_COLOR, GRID, MUTED, TEXT, _style

# (label, goals ok, goals, sub-tasks ok, sub-tasks, first attempt?)
ROUNDS = [
    ("Mid-term, round 1 (HITL, 15-16 Nov)", 5, 6, 27, 30, True),
    ("Final test, official (HITL, 25 Nov)", 1, 1, 4, 4, True),
    ("Re-runs after fixes (HITL, 20-25 Nov)", 28, 28, 107, 108, False),
    ("Harness, 22 Nov", 14, 18, 28, 36, False),
    ("Harness, 7 Dec", 19, 19, 43, 43, False),
    ("Final code, automated (17 Dec)", 7, 7, 25, 25, False),
    ("Final code, HITL (17 Dec)", 5, 7, 24, 35, True),
]

# First complete delivery of each official task on 17 Dec, then the revision round if one was asked for:
# Wall-clock totals from runs.jsonl where rounding the parts would change the label (688.45 + 393.66 s).
TOTAL = {"Final test 9": 1082}
# (label, agent s, human wait s, revision wall s)
DEC17 = [
    ("Final test 9", 650, 39, 394),
    ("Software T1", 410, 101, 578),
    ("Software T2", 441, 85, 0),
    ("Newsroom T1", 453, 15, 812),
    ("Newsroom T2", 900, 97, 0),
    ("Fund T1", 247, 38, 0),
    ("Fund T2", 667, 33, 0),
]


def overview(plt, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(3.4, 0.4 * len(ROUNDS) + 0.55))
    h = 0.36
    for k, (label, go, gn, so, sn, first) in enumerate(ROUNDS[::-1]):
        g, s = 100 * go / gn, 100 * so / sn
        ax.barh(k + h / 2, g, height=h * 0.92, color=COND_COLOR["off"], linewidth=0, zorder=2,
                label="Goals" if k == 0 else None)
        ax.barh(k - h / 2, s, height=h * 0.92, color=COND_COLOR["cold"], linewidth=0, zorder=2,
                label="Sub-tasks" if k == 0 else None)
        ax.text(g + 1, k + h / 2, f"{go}/{gn}", va="center", fontsize=6, color=TEXT)
        ax.text(s + 1, k - h / 2, f"{so}/{sn}", va="center", fontsize=6, color=TEXT)
    ax.set_yticks(range(len(ROUNDS)))
    ax.set_yticklabels([("* " if r[5] else "") + r[0] for r in ROUNDS[::-1]], fontsize=6.3)
    ax.set_xlim(0, 132)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Completed (%)", fontsize=7)
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, fontsize=6.5, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2,
              handlelength=0.9, borderaxespad=0.2)
    fig.tight_layout()
    fig.savefig(out / "fig_overview.pdf")
    plt.close(fig)


def times(plt, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(3.4, 2.25))
    data = DEC17[::-1]
    gap = 6  # 2 px-ish surface gap between stacked segments, in seconds at this scale
    for y, (label, agent, wait, rev) in enumerate(data):
        ax.barh(y, agent, height=0.6, color=COND_COLOR["off"], linewidth=0, zorder=2,
                label="Agent time" if y == 0 else None)
        ax.barh(y, wait, left=agent + gap, height=0.6, color=COND_COLOR["cold"], linewidth=0, zorder=2,
                label="Waiting for the human" if y == 0 else None)
        if rev:
            ax.barh(y, rev, left=agent + wait + 2 * gap, height=0.6, color=COND_COLOR["warm"], alpha=0.55,
                    linewidth=0, zorder=2, label="Revision round" if label == "Newsroom T1" else None)
        ax.text(agent + wait + (rev + 2 * gap if rev else gap) + 12, y, f"{TOTAL.get(label, agent + wait + rev):.0f}",
                va="center", fontsize=6, color=TEXT)
    ax.set_yticks(range(len(data)))
    ax.set_yticklabels([d[0] for d in data], fontsize=6.8)
    ax.set_xlim(0, 1450)
    ax.set_xlabel("Seconds (wall clock)", fontsize=7)
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, fontsize=6.2, loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=3,
              handlelength=0.9, columnspacing=0.8, borderaxespad=0.2)
    fig.tight_layout()
    fig.savefig(out / "fig_time_dec17.pdf")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/report/figures")
    a = ap.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _style(plt)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    overview(plt, out)
    times(plt, out)
    print("wrote", out / "fig_overview.pdf", out / "fig_time_dec17.pdf")


if __name__ == "__main__":
    main()
