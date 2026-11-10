# Second batch: Python, pytest, Docker and artifacts

## Setup

Implementation is in the active `multi-agent-platform/` repository, not the sibling
reference package. Run all commands below from `multi-agent-platform/`.

Docker Desktop for Apple Silicon was installed from Docker's official arm64 disk
image. Its application signature was verified before installation. Docker Desktop
must be running; any first-launch license or system permission prompts must be
handled by the user. No license acceptance was automated.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
docker info
docker build -t mas-agent:latest -f docker/Dockerfile.agent .
.venv/bin/python -m pytest -q -m 'not docker'
.venv/bin/python -m pytest -q -m docker
LLM_PROVIDER=mock .venv/bin/mas agents
```

The Docker CLI normally installs under `~/.docker/bin`; if it is not in PATH,
use `/Applications/Docker.app/Contents/Resources/bin/docker` for the commands above.
The backend also recognises that bundled CLI location. Application files, Docker
images and the virtual disk are local machine state, not repository contents.

The configured backend is `docker`. To run trusted local development examples,
explicitly set `sandbox.backend: local` in `configs/system.yaml`. Unit-test fixtures
select local mode independently of this default. Missing Docker/daemon/image never
triggers local fallback. Integration tests are opt-in (`-m docker`); if prerequisites
are unavailable, they skip with a reason, which is not a successful container validation.

## Execution and interfaces

- `run_python(code=None, path=None, args=None)` requires exactly one of `code` or
  `path`. A supplied path must be an existing workspace `.py` file. Inline code
  uses a unique `_scratch/run-<id>.py`; workspace modules are importable.
- `run_tests(path='.')` uses a unique pytest configuration, disables external
  plugin autoload and caching, and restricts conftest discovery to the workspace.
  Workspace tests and conftest fixtures still work. Empty collection, failing tests,
  startup failures and timeouts return explicit errors and the available report.
- Both call `SandboxManager.run_command`. Per-agent locks cover preparation,
  execution and result conversion. Different agents may execute concurrently.
  Commands are argument lists, not shell strings.
- Settings default to 60 s Python, 120 s pytest, 65,536 retained bytes per stream,
  1 CPU, 512 MiB memory and 128 processes. Output continues to be drained after
  truncation, so an output flood does not create an unbounded capture buffer.
- Local runs receive an allowlisted environment and a workspace-only PYTHONPATH.
  Docker's host CLI may use HOME to locate its context; HOME, API keys and tokens
  from the host are not injected into the container.
- Each Docker invocation uses a disposable non-root container, a single workspace
  bind mount, a read-only root filesystem, a 64 MiB `/tmp` tmpfs, no capabilities,
  no new privileges and, by default, no network. The host UID/GID are used for
  workspace write access on the tested Mac (root hosts use UID/GID 1000 and must
  grant that user workspace write permission). Docker Desktop's normal filesystem
  sharing must permit the workspace path.
- Timeout kills local process groups and forcibly removes Docker containers.
  Partial stdout/stderr and files survive in the result. Cleanup uncertainty is
  surfaced as an error; no cleanup of unrelated containers is performed.
- Content snapshots compare size and SHA-256. `ToolResult.file_changes` is an
  additive, default-empty field with `created`, `modified`, `deleted` relative-path
  lists. Existing `ToolResult.artifacts` holds current created/modified absolute
  paths. Gateway logs record both. Task artifact collection now retains outputs
  from failed tools and filters removed/invalid files before sharing.
- Snapshots exclude `.git`, `.venv`, `_scratch`, `__pycache__`, `.pytest_cache` and
  symbolic links. Modification times alone are not used to detect changes.

Local mode is not an OS security sandbox. Docker's workspace mount remains writable;
resource limits do not impose a total quota on files written into that mount. The
initial image intentionally provides Python and pytest only; additional project
libraries must be explicitly added to the image if a future experiment needs them.

## Experiments and verification — 2026-11-10

Environment: Apple Silicon Mac, macOS 15.6.1; Docker Engine 29.9.3. The image was
built locally as `mas-agent:latest` from `python:3.11-slim` with pytest 9.2.0.
Image ID: `sha256:8d73dce5d2696aa031963556bf87512b51e6f3e1ab4d5ed6a489b09125eef409`
(arm64, approximately 247 MB).

| Experiment | Observed result |
| --- | --- |
| First-batch regressions and new offline tests | 57 passed, including the original 45 tests |
| Real Docker suite | 6 passed; no container-test skips |
| Final combined acceptance | 63 passed in 13.33 seconds; no leftover experiment containers |
| Docker identity, secrets and root filesystem | Non-root; fake host keys absent; root filesystem writes refused; `/tmp` and workspace writes succeeded |
| Agent boundary | Other agent workspace files inaccessible and unchanged |
| Real pytest | Passing, failing and empty-collection cases correctly distinguished |
| Network isolation | A bridge-connected positive control reached a temporary HTTP service; the isolated execution could not |
| Timeout/output | Infinite output truncated; partial file retained; newly started `mas-` container absent after cleanup |
| Missing image | Explicit failure; no host output file created |
| Complete workflow | MockLLM planner/coder created program and tests, ran pytest and Python in real containers, generated `report.md`, and recorded it in the task artifacts |
| Partial failed outputs | Returned in tool artifacts/logs and task collection; deleted outputs filtered |

JUnit results are saved locally in `runtime/experiments/nov10/offline.xml` and
`runtime/experiments/nov10/docker.xml` (gitignored). Final combined acceptance is
also recorded in `runtime/experiments/nov10/combined.xml`. To refresh them:

```bash
.venv/bin/python -m pytest -q -m 'not docker' --junitxml=runtime/experiments/nov10/offline.xml
.venv/bin/python -m pytest -q -m docker --junitxml=runtime/experiments/nov10/docker.xml
```

No model API request, paid search service, live GitHub push, or image publication
was used. Real HKGAI integration still depends on course credentials and quota.
