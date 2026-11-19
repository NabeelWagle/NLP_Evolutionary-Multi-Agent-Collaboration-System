# First batch: tools and workspace isolation

This records the first-batch state. Execution limitations listed here are superseded
by [the second batch](second_batch_execution.md).

Implementation lives in `src/mas_platform/tools/` and `src/mas_platform/sandbox/`.
The sibling `member3_ji_guangning` package is reference material, not the active application.

## Setup and offline verification

Run from `multi-agent-platform/`:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
LLM_PROVIDER=mock .venv/bin/mas agents
```

No model key is needed for tests. HTTP responses use `httpx.MockTransport`, Git commits
use temporary repositories, and push tests substitute the subprocess call. The MockLLM
integration test exercises search, fetch, write, append, search-in-files and commit in
sequence. It does not connect to an external service or perform a real push.

## Capabilities

- `web_search(query, max_results=5)`: DuckDuckGo HTML, then Bing, then Wikipedia on
  errors or empty results; 1–10 results as title, URL and snippet. These public
  endpoints may rate-limit or change their HTML; all failures are reported to the caller.
- `fetch_url(url, max_chars=8000)`: HTTP(S) text/HTML/JSON only, title/body extraction,
  script/navigation filtering, 25-second HTTP timeout, 2 MB decoded download limit,
  and 500–20,000-character body output limit. JavaScript is not executed.
- File tools: UTF-8 read/write/update/append, approved deletion, recursive listing
  (up to 300 files), and case-insensitive regex search (up to 100 matching lines).
  Binary document formats such as PDF, DOCX and PPTX are rejected. Read/write,
  append and update enforce `sandbox.max_file_kb` (default 512 KB); searches skip
  oversized files and excluded document formats. Update replaces the first exact match.
- `git_commit(message, repo_path='.')`: initialise a local repository if needed,
  stage workspace changes, commit as `agent-<id>`, and handle a clean index.
  Secret/runtime paths (`.env*`, `.venv`, `_scratch`, `inbox`, `__pycache__`, PEM/key
  files) are excluded at all depths. Already-staged matching paths cause refusal;
  this filename filter is not a general secret-content detector.
- `git_push(remote_url, branch='main', repo_path='.')`: GitHub HTTPS only, no
  credential URLs, queries, or fragments. Requires `GITHUB_TOKEN` and gateway
  approval. Credentials are passed via temporary process-level Git configuration,
  scrubbed from output, and never stored in the remote or command-line arguments.
  Git hooks and global credential helpers are disabled for these tool commands.

Existing tool names and `ToolResult`/`ToolContext` contracts remain unchanged.
Optional `max_chars` and search `path` arguments are now exposed in tool schemas.
Critical operations fail closed if an approval interface is missing or denies them.
The evaluation harness may explicitly use `AutoHuman`; normal manual use should use
CLI approval, especially for push and delete.

## Workspace boundaries and second-batch work

Files are under `runtime/agents/<agent_id>/workspace/`. Agent IDs are validated;
absolute paths, parent traversal and symbolic links are rejected. Recursive file
operations skip links. Explicit sharing copies into the receiver's
`inbox/<sender>/`. Runtime data, local environments and secrets are gitignored.

This is a tool-level directory boundary, not an operating-system security sandbox:
it does not defend against hostile concurrent processes or hard links. `run_command`
uses a restricted environment, but the existing `run_python` tool still launches its
own local subprocess. Wiring Python/pytest execution through the sandbox, Docker
isolation and complete artifact tracking belong to the second batch. Do not run
untrusted generated code assuming container isolation is already active.

## Real-service verification

Search/fetch can be tested without a paid search API. A real agent run requires the
course HKGAI/DeepSeek credentials in a local `.env` (copy `.env.example` first).
Never commit `.env` or tokens. No model API request is made by the offline checks.
Use a separately designated test repository and normal approval for a future live
push check; the first-batch tests do not modify GitHub.

## Verification record (2026-11-08)

- Offline suite: 45 tests passed, including the existing 9 regression tests.
- `LLM_PROVIDER=mock .venv/bin/mas agents`: all four agents listed.
- `pip check`: no broken requirements. `git diff --check`: passed.
- Live Python.org HTML fetch: succeeded. A subsequent extraction fix removes
  empty navigation list markers and is covered by the offline HTML fixture.
- Live search: DuckDuckGo POST/GET and Lite connections timed out on this network;
  Wikipedia returned HTTP 403 with its robot-policy notice. Fallback/error handling
  is verified offline, but successful live search remains unverified here. Check
  network reachability and endpoint policy before relying on it for evaluation.
- No live model API call or real GitHub push was performed. Docker/pytest execution
  and the existing `run_python` subprocess path remain second-batch work.
