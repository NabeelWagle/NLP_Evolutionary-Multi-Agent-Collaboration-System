#!/usr/bin/env bash
# One command to set up and run the project. Safe to run again and again:
# every step checks first and only does what is missing.
#
#   ./start.sh          check/setup everything, then open the web UI
#   ./start.sh cli      same, then open the terminal group chat instead
#   ./start.sh setup    only check/setup, don't start anything
#   ./start.sh test     check/setup, then run the unit tests
#   ./start.sh ui lab        open the UI on a team you imported (mas import-team ... --name lab)
set -euo pipefail
cd "$(dirname "$0")"                      # always run from multi-agent-platform/

IMAGE="mas-agent:latest"
MODE="${1:-ui}"
TEAM="${2:-}"                       # optional: general | software | newsroom | fund
TEAM_ARG=()
[ -n "$TEAM" ] && TEAM_ARG=(--team "$TEAM")
ok()   { printf "  \033[32m✔\033[0m %s\n" "$1"; }
info() { printf "  \033[34m→\033[0m %s\n" "$1"; }
fail() { printf "  \033[31m✘ %s\033[0m\n" "$1"; exit 1; }
step() { printf "\n\033[1m%s\033[0m\n" "$1"; }

# ---------------------------------------------------------------- 1. Python
step "1/6 Python"
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    PY="$c"; break
  fi
done
[ -n "$PY" ] || fail "Python 3.10+ not found. Install it from https://www.python.org/downloads/ and run ./start.sh again."
ok "$($PY --version) ($PY)"

# ---------------------------------------------------------------- 2. virtual environment
step "2/6 Virtual environment (.venv)"
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  ok ".venv already exists"
else
  info "creating .venv"
  rm -rf .venv
  "$PY" -m venv .venv
  ok ".venv created"
fi

# ---------------------------------------------------------------- 3. packages
step "3/6 Packages"
# check that packages are installed without importing them (importing gradio alone takes ~30s)
if .venv/bin/python -c 'import importlib.util as u, sys; sys.exit(not all(u.find_spec(m) for m in ["mas_platform", "gradio", "pytest", "httpx", "yaml", "pydantic"]))' 2>/dev/null \
   && [ -x .venv/bin/mas ] && [ pyproject.toml -ot .venv/bin/mas ]; then
  ok "already installed"
else
  info "installing project + UI + test packages (first time takes a few minutes)"
  if command -v uv >/dev/null 2>&1; then
    uv pip install -q -p .venv -e ".[dev,ui]"
  else
    .venv/bin/python -m ensurepip -q >/dev/null 2>&1 || true
    .venv/bin/python -m pip install -q --upgrade pip
    .venv/bin/python -m pip install -q -e ".[dev,ui]"
  fi
  touch .venv/bin/mas
  ok "installed"
fi

# ---------------------------------------------------------------- 4. API key (.env)
step "4/6 API key (.env)"
ENV_FILE=""
for f in .env ../.env; do [ -f "$f" ] && { ENV_FILE="$f"; break; }; done
if [ -z "$ENV_FILE" ]; then
  cp .env.example .env
  fail "Created multi-agent-platform/.env — open it, paste your HKGAI/DeepSeek key after LLM_API_KEY=, save, then run ./start.sh again."
fi
KEY="$(grep -E '^LLM_API_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d ' "'"'"'' || true)"
if [ -z "$KEY" ] || [ "$KEY" = "your-key-here" ] || [ "$KEY" = "sk-your-key-here" ]; then
  fail "No API key in $ENV_FILE — paste your key after LLM_API_KEY=, save, then run ./start.sh again."
fi
ok "key found in $ENV_FILE (…${KEY: -4})"

# ---------------------------------------------------------------- 5. Docker running
step "5/6 Docker (code sandbox)"
BACKEND="$(grep -E '^[[:space:]]*backend:' configs/system.yaml | head -1 | awk '{print $2}')"
if [ "$BACKEND" != "docker" ]; then
  ok "sandbox backend is '$BACKEND' — Docker not needed"
else
  DOCKER="$(command -v docker || true)"
  if [ -z "$DOCKER" ] && [ -x /Applications/Docker.app/Contents/Resources/bin/docker ]; then
    DOCKER=/Applications/Docker.app/Contents/Resources/bin/docker
  fi
  [ -n "$DOCKER" ] || fail "Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run ./start.sh again."
  if "$DOCKER" info >/dev/null 2>&1; then
    ok "Docker is running"
  else
    info "Docker is not running — starting Docker Desktop"
    if [ "$(uname)" = "Darwin" ]; then open -a Docker || true; fi
    for i in $(seq 1 60); do               # wait up to ~3 minutes
      sleep 3
      if "$DOCKER" info >/dev/null 2>&1; then break; fi
      if [ $((i % 5)) -eq 0 ]; then info "still waiting for Docker… ($((i * 3))s)"; fi
    done
    "$DOCKER" info >/dev/null 2>&1 || fail "Docker did not start. Open Docker Desktop yourself, wait until it says 'running', then run ./start.sh again."
    ok "Docker is running"
  fi

  # ---------------------------------------------------------------- 6. Docker image
  step "6/6 Docker image ($IMAGE)"
  if "$DOCKER" image inspect "$IMAGE" >/dev/null 2>&1; then
    ok "image already built"
  else
    info "building the image (first time only, ~5-10 minutes)"
    "$DOCKER" build -t "$IMAGE" -f docker/Dockerfile.agent .
    ok "image built"
  fi
fi

# ---------------------------------------------------------------- run
printf "\n\033[32m✔ Everything is ready.\033[0m\n\n"
case "$MODE" in
  setup) echo "Start the UI with:  ./start.sh" ;;
  test)  .venv/bin/python -m pytest -q ;;
  cli)   exec .venv/bin/mas ${TEAM_ARG[@]+"${TEAM_ARG[@]}"} chat ;;
  ui)    echo "Opening the web UI at http://127.0.0.1:7860  (stop with Ctrl+C)"; exec .venv/bin/mas ${TEAM_ARG[@]+"${TEAM_ARG[@]}"} ui ;;
  *)     fail "unknown option '$MODE' (use: ui, cli, setup, test; optionally followed by a team name, see: .venv/bin/mas teams)" ;;
esac
