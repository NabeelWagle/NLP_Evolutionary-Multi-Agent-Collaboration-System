# Evolutionary Multi-Agent Collaboration System

A web app where you work with a **team of AI agents**. You give the team a goal. The agents plan it, pick who does
what, ask you when something is unclear, use real tools in their own private folders, and **learn from every
task**.

ARIN5202 (HKUST). Team: Nabeel Wagle, LIU Jiayu, JI Guangning, GU Tianyang.

## Submission

Everything to hand in is in [`submission_documents/`](submission_documents/):

| File | What it is |
|---|---|
| `ARIN5202_Final_Report.pdf` | Test results and performance report |
| `ARIN5202_Architecture_Document.pdf` | System architecture document |
| `ARIN5202_Final_Test_Results.pdf` | Final test: the 10-task final dataset and the mid-term set, run on 18–19 Dec |
| `ARIN5202_Final_Presentation_v3.pptx` | Slides (editable PowerPoint) |

## Final test results (18–19 Dec 2026)

| Test set | Passed | Notes |
|---|---|---|
| **Final dataset** | **9 / 10** | All 9 on the first try. Test 1 is partial: its mock labels were fixed but not shipped. |
| **Mid-term set** | **5 / 6** | 1 on the first try, 4 after one correction. Fund Task 2 failed: the agents ran out of steps, so there is no slide deck. |

| 9 (final test) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 10 |
|---|---|---|---|---|---|---|---|---|---|
| ✅ | 🟡 partial | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

*Passed* means the final delivery was checked against the task and found correct. The agents recalled 601 lessons, 287
of them learned by another team. In a later trial that also let the planner read saved
lessons, 16 of 18 newsroom and fund plans had a final check and a fix step with memory, against 1 of
18 without ([all runs](multi-agent-platform/experiments/results/memory_onoff.md)). Charts and every request are in `ARIN5202_Final_Test_Results.pdf`; the exported chats
are in [`evaluation-exports/`](evaluation-exports/).

## How it works (in short)

1. You post a goal in the group chat.
2. The coordinator asks you questions if key information is missing.
3. The planner splits the goal into 1–6 sub-tasks. The agents bid 0–10 on each one and the best fit wins.
4. You approve the plan, or deny it and say what to change (the team re-plans and asks again).
5. The agents do the work, independent parts in parallel. Each agent has up to 60 tool steps per sub-task. A failed
   step is retried, then re-planned once.
6. Deleting files and `git push` always ask you first.
7. After each step, the agent writes a lesson into its role's memory. Next time it recalls the most useful ones.

Full design: the architecture document. Code map: [`multi-agent-platform/README.md`](multi-agent-platform/README.md).

## How to run (Mac / Linux)

You need Python 3.10+ and an HKGAI API key. Docker is not needed.

```bash
git clone https://github.com/NabeelWagle/NLP_Evolutionary-Multi-Agent-Collaboration-System.git
```
```bash
cd NLP_Evolutionary-Multi-Agent-Collaboration-System/multi-agent-platform
```
```bash
./start.sh
```

The first start creates `.venv`, installs the packages and creates `multi-agent-platform/.env`. Put your key in it:

```
LLM_API_KEY=your-key
SERPAPI_API_KEY=optional-search-key
```

The final runs used the course's updated model. To use it, also set `LLM_MODEL=t2_deepseek-v4-1-flash-1017_fp8_1m`.

Run `./start.sh` again. The browser opens **http://127.0.0.1:7860**. Stop with `Ctrl+C`.

Run the unit tests (offline, no key needed):

```bash
./start.sh test
```

## Running a test case

1. In the web UI, use **Import a team** and upload the test's role file (`01_role_initialization.md`).
2. Pick the team, click **New chat** and post Task 1. Answer the questions and approve the plan.
3. Post Task 2 in the **same chat**.
4. Open the **Files** tab and click **Export this chat** (dialogue, files, memory and metrics as a zip).

The same from the terminal, inside `multi-agent-platform/`:

```bash
.venv/bin/mas import-team path/to/01_role_initialization.md --name lab
```
```bash
./start.sh ui lab
```
```bash
.venv/bin/mas --team lab export
```

## Where things are

| Path | What |
|---|---|
| `multi-agent-platform/src/mas_platform/` | the code |
| `multi-agent-platform/configs/` | model, step limits, approval rules, memory settings |
| `multi-agent-platform/docs/` | report, architecture document and final test results (LaTeX sources) |
| `multi-agent-platform/experiments/` | evaluation scripts and run logs |
| `evaluation-exports/` | exported chats of the test runs, and the role memory after the final test (`memory_roles_2026-12-19.zip`); [its README](evaluation-exports/README.md) says which are results and which are examples |
| `multi-agent-platform/runtime/` | chats, files and memory on your machine (not in git) |

## Troubleshooting

| Problem | Fix |
|---|---|
| `permission denied: ./start.sh` | `chmod +x start.sh` |
| "No API key" | put `LLM_API_KEY=...` in `multi-agent-platform/.env` |
| `401` or `404` from the API | check the key; the base URL is `https://test-new-api.hkchat.app` |
| Port 7860 in use | stop the old UI, or `.venv/bin/mas ui --port 7861` |
| Web search is slow | add `SERPAPI_API_KEY` to `.env` |
