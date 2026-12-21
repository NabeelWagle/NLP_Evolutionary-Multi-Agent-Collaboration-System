# Memory on/off test: rules fixed before the first run (19 Dec 2026)

- Code: branch nabeel/memory-test (final code 66f3cd7 + the planner reads the coordinator's lessons). Same code and
  model in both arms; only `memory.enabled` changes. Off = no lessons read or written by the planner or the agents.
- Tasks: 2 (reimbursement), 5 (portfolio), 7 (workshop); then 1 (lending) if time allows. They were chosen because
  they hit the step limit in the final runs (2, 5, 7) or were only partial (1). Two runs per task and arm.
- Memory on starts from a copy of the memory left by the final runs WITHOUT every lesson learned in that same task
  (by team or by run id). Each run has its own copy, so runs cannot learn from each other.
- Human: automatic. Every plan is approved, every question gets the same fixed answer. No corrections.
- A run stopped by an LLM/API outage is repeated and listed; no other run is dropped or repeated.

Measured per run:
1. Delivery correct? Checked against the task text, blind (folders get random codes; the arm is revealed afterwards).
2. Step-limit stops, retries, re-plans, sub-tasks completed.
3. Agent time, LLM calls, tokens.
4. First plan, judged blind: (a) somebody who did not write the final deliverable checks it after its last planned
   change; (b) a step applies what a check finds.

Claim "memory helped" for a measure only if the on-runs are better in total and not worse in more than one task.
With 2 runs per cell there is no significance test; we report every run.

Addition, written before any of its plans were made (the 12 full runs were already running, no result seen):
first plans only, all 10 final tasks, 3 plans per task and arm (60 plans), same memory rule (own-task lessons
removed), same fixed answer. Plans are judged blind for (a) and (b) above, with the codes revealed afterwards.
One plan for Task 10 with memory on was seen in the UI check before this; it is not counted.
