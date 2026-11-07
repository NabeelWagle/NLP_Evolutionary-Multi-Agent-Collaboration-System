"""Pass/fail checks for individual tasks and overall goal completion.

TODO(Member 4 - GU Tianyang): implement check types referenced from the task files, e.g.
  {"type": "file_exists", "agent": "coder", "path": "fib.py"}
  {"type": "file_contains", "agent": "writer", "path": "report.md", "text": "Conclusion"}
  {"type": "answer_contains", "text": "42"}
  {"type": "python_runs", "agent": "coder", "path": "fib.py"}
  {"type": "llm_judge", "rubric": "..."}   # DeepSeek grades the final answer 0/1
Each check returns (passed: bool, detail: str).
"""
