"""Computes and reports task completion rate and elapsed execution time.

TODO(Member 4 - GU Tianyang): implement from a list of controller RunReport objects:
  - goal completion rate      = goals passing all checks / total goals
  - sub-task completion rate  = sum(subtasks_succeeded) / sum(subtasks_total)
  - crash rate                = runs with RunReport.error set / total
  - execution time            = per-goal duration_s, mean / median / p90 / total
  - LLM usage                 = llm.usage.as_dict() (calls, tokens)
  - memory growth             = number of MemoryRecords per agent before/after the suite
Output both JSON and a Markdown table (for the final report).
"""
