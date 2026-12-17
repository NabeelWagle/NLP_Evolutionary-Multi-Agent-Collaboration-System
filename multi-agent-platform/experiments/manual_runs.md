# Manual test runs on the final code (17–18 Dec)

Each run is one task in the web UI, with a human answering the agents. Use the same answers as below so
runs on different machines are comparable.

## Setup (once)

```bash
git fetch && git checkout feat/final-evaluation && git pull
cd multi-agent-platform
```

In `multi-agent-platform/.env` (never commit this file):

```
LLM_BASE_URL=https://test-new-api.hkchat.app
LLM_API_KEY=<HKGAI key from the TA's announcement>
LLM_MODEL=t2_hkgai-v3_fp8_1m_e7
SERPAPI_API_KEY=<SerpAPI key from the TA's announcement>
```

Then `.venv/bin/python -m pytest -q tests/unit` (all should pass) and `./start.sh`.

## How to run a task

1. Pick the team in the **Team** dropdown and click **+ New chat** (each chat has its own memory, so a
   second task in the same chat can use what the first one learned).
2. Paste the task text and send it.
3. Answer questions with the text below. If an agent asks something not covered, answer briefly and
   note what you said.
4. Plan approval: approve if every needed role takes part and nothing in the task is missing; otherwise
   deny and say what to change. Note what you did.
5. If the server disconnects ("Server disconnected without sending a response"), let the platform retry.
   Do not post the task again.
6. When it finishes, read the output. If something is wrong (a number, a made-up quote, a broken limit),
   ask once for a revision in the chat and note what you asked.
7. Click **Export this chat** and send the zip (it is in `runtime/teams/<team>/export/`) to Thomas, with
   a few lines: task, result, what you answered, approved or denied, revisions asked, problems seen.

## Software team

**Task 1**
```
Our team currently manages meeting rooms using a shared spreadsheet. We often run into double bookings and records that are not updated after cancellations. Please build a usable meeting room booking system that makes it easy to check availability, book rooms, and cancel bookings. Show me what you have built and explain how to use it. If you need to understand how we work or need other information, you can ask me in the group.
```
Answer:
```
1. We have 5 rooms: Harbour (4 people), Peak (6), Lantau (8), Kowloon (12, has a projector), Victoria (20, has video conferencing). Bookable 08:00–20:00 on weekdays, in 30-minute slots. 2. About 40 colleagues in our department. No login needed: each booking records the person's name, email and a short purpose, and only the person who booked (same email) or an admin can cancel it. 3. It must be shared live: a small server on one office computer that everyone opens by URL on the office network. It should run with just Python, with no extra installs. Rules: no double bookings, ever; one booking is at most 4 hours; you can book up to 30 days ahead, never in the past; cancelled bookings must free the slot immediately but stay visible in the history.
```
If asked where to push: `Don't push yet. Keep it committed and tagged locally; I will give you the repository later.`

**Task 2** (same chat, after Task 1)
```
Extend the meeting room booking system with an interactive dashboard for the person managing the rooms. For a selected date range, it should show how often each room is booked, the total time reserved, the busiest days and times, and how often bookings are cancelled. Use clear charts and summaries so the manager can identify heavily used and underused rooms and decide whether to change room allocation. Use the system's booking records; You can ask me about unclear requirements during development.
```
Answer:
```
1. Build it into the existing app.py as a new /dashboard page on the same server, so there is still only one thing to start. 2. Admins only: the page should ask for an admin email and refuse others, consistent with the existing admin rules. 3. Default range: the last 30 days, with a date-range picker. Use simple bar charts for bookings and hours per room, a day-of-week × hour heatmap for the busiest times, and a cancellation-rate table. Keep it Python standard library only, with no external JavaScript libraries or CDNs.
```

## Newsroom

**Task 2** (fact-check)
```
Please investigate the following claim: "AI-writing detectors can reliably determine whether a university student's assignment was written by AI." Examine the evidence and produce a fact-check article for students and faculty explaining your conclusion and any remaining uncertainty. You can discuss the interpretation of the claim, editorial angle, and questions that arise with me during the process.
```
Answer:
```
1. Interpret "reliably determine" as: accurate enough that a university could use a detector's result as evidence in an academic-integrity case. Pay special attention to false positives, including for non-native English writers. 2. Focus only on text-based detectors for written assignments. Exams, code and admissions are out of scope. 3. Give a clear, evidence-based conclusion, plus practical guidance for students and for faculty. Keep the uncertainties visible and do not overstate the evidence.
```
Check the result for quotes or statistics that are not in a cited source.

## Securities Investment Fund Team

**Task 1**
```
I am 25 years old, have HKD 1,000,000, and would like to invest in US stocks. Please research and develop a simulated investment proposal for me, explain the reasons for the allocation and its risks, and prepare an introduction I can understand. You can ask me further questions about my investment objectives, time horizon, and risk preferences.
```
Answer:
```
1. Long-term growth over about 10–15 years. I may want to use part of it (around HKD 200,000) for a home down payment in about 5 years. 2. Moderate risk. I can accept a temporary 20–25% drop, but a 30–40% drop would make me uncomfortable. 3. No single stock above 10% of the portfolio; prefer low-cost ETFs as the core. No dividend income needed. Please also consider the USD/HKD exchange rate and US dividend withholding tax for a Hong Kong investor.
```
Check that the allocation adds up to 100%, no single stock is above 10%, the HKD 200,000 is kept in low-risk
assets, and the risk team checked the final proposal (not only the research note).
