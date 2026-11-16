"""Create a team from a test's role file (e.g. `01_role_initialization.md`).

    mas import-team "scenario_2_newsroom/01_role_initialization.md" [--name newsroom]
    -> configs/teams/newsroom.yaml   (then: mas --team newsroom ui)

The role file format used by the course tests:
    # Scenario 2: Newsroom
    | Agent ID | Role |
    | `chief_editor` | Editor-in-Chief |
    ## Editor-in-Chief (chief_editor)
    ```text
    You are the editor-in-chief ...
    ```
Agents are taken in table order; the first one is the coordinator. Prompts are copied word for word.
If a file doesn't follow this format, one LLM call extracts the same information instead.
Tools are chosen from each role's name and prompt with simple keyword rules (see `tools_for`).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .settings import DEFAULT_TEAM, PROJECT_ROOT

TEAMS_DIR = PROJECT_ROOT / "configs" / "teams"
FILE_TOOLS = ["read_file", "write_file", "update_file", "append_file", "list_files", "search_files", "copy_files"]
WEB_TOOLS = ["web_search", "fetch_url"]
# whole-word starts, e.g. "analy" matches analyst/analysis but "qa" doesn't match inside other words
CODE_WORDS = re.compile(r"\b(develop|engineer|software|program|coding|code|tests?\b|testing|qa\b|data|analy|"
                        r"quant|research|risk|scien|statistic|financ)", re.I)
BUILDER_WORDS = re.compile(r"\b(developer|programmer|coder|software engineer)", re.I)
GIT_WORDS = re.compile(r"\b(release|version|deploy|devops|repositor|git\b)", re.I)
LIMITS = {"llm": {"max_tokens": 16000, "timeout_s": 300}, "runtime": {"max_agent_steps": 40},
          "sandbox": {"python_timeout_s": 120, "pytest_timeout_s": 180}}

EXTRACT_PROMPT = """This document defines a team of AI agents. Extract the team title and, for every agent in the
order given, its id (snake_case), role name and its full role prompt copied word for word.
Return a json object: {{"title": "...", "agents": [{{"id": "...", "role": "...", "prompt": "..."}}]}}

Document:
{text}"""


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:40] or "team"


def tools_for(role: str, prompt: str) -> list[str]:
    """Pick tools from the role's words. Everyone can read/write files and search the web."""
    words = f"{role} {prompt}"
    tools = list(FILE_TOOLS) + list(WEB_TOOLS)
    is_git = bool(GIT_WORDS.search(words))
    if is_git or CODE_WORDS.search(words):
        tools += ["run_python", "run_tests"]
    if BUILDER_WORDS.search(role):
        tools.insert(4, "delete_file")
    if is_git:
        tools += ["git_commit", "git_tag", "git_pull", "git_push"]
    return tools


def parse_role_file(text: str) -> dict[str, Any]:
    """Parse the course's role-file format. Returns {"title", "agents": [{"id","role","prompt"}]}."""
    title_m = re.search(r"^#\s+(?:Scenario\s*\d+\s*[:\-]\s*)?(.+?)\s*$", text, re.M)
    title = title_m.group(1).strip() if title_m else "Imported team"
    rows = re.findall(r"^\|\s*`?([A-Za-z][\w-]*)`?\s*\|\s*([^|\n]+?)\s*\|\s*$", text, re.M)
    agents, seen = [], set()
    for agent_id, role in rows:
        if agent_id.lower() in ("agent", "agent_id", "id") or set(role) <= {"-", " ", ":"} or agent_id in seen:
            continue
        seen.add(agent_id)
        # the prompt: first fenced block after the "## <Role> (<id>)" heading
        sec = re.search(rf"^##[^\n]*\(\s*`?{re.escape(agent_id)}`?\s*\)[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S)
        prompt = ""
        if sec:
            block = re.search(r"```[a-zA-Z]*\n(.*?)```", sec.group(1), re.S)
            prompt = (block.group(1) if block else sec.group(1)).strip()
        agents.append({"id": agent_id, "role": role.strip(), "prompt": " ".join(prompt.split())})
    return {"title": title, "agents": agents}


def extract_with_llm(llm: Any, text: str) -> dict[str, Any]:
    data = llm.chat_json([{"role": "user", "content": EXTRACT_PROMPT.format(text=text[:20000])}],
                         temperature=0.0, max_tokens=6000)
    agents = []
    for a in data.get("agents") or []:
        aid = slug(str(a.get("id") or a.get("role") or ""))
        if aid and aid not in {x["id"] for x in agents}:
            agents.append({"id": aid, "role": str(a.get("role") or aid).strip(),
                           "prompt": " ".join(str(a.get("prompt") or "").split())})
    return {"title": str(data.get("title") or "Imported team"), "agents": agents}


def read_team_source(path: str | Path) -> str:
    p = Path(path)
    if p.is_dir():   # a scenario folder: use its role file
        found = sorted(p.glob("*role*.md")) or sorted(p.glob("*.md"))
        if not found:
            raise ValueError(f"No role file (*.md) in {p}")
        p = found[0]
    return p.read_text(encoding="utf-8")


def build_team(text: str, llm: Any = None, name: str | None = None) -> dict[str, Any]:
    parsed = parse_role_file(text)
    if len(parsed["agents"]) < 2 and llm is not None:
        parsed = extract_with_llm(llm, text)
    if len(parsed["agents"]) < 2:
        raise ValueError("Couldn't find at least 2 agents (expected a table of `id` | Role and a prompt per role).")
    team_name = slug(name or parsed["title"])
    if team_name == DEFAULT_TEAM:
        team_name = f"{team_name}_team"
    agents = [{"id": a["id"], "role": a["role"],
               "description": a["prompt"] or f"You are the {a['role']} of this team.",
               "tools": tools_for(a["role"], a["prompt"])} for a in parsed["agents"]]
    return {"name": team_name, "title": parsed["title"], "coordinator": agents[0]["id"], **LIMITS, "agents": agents}


def write_team(team: dict[str, Any], teams_dir: Path | None = None, force: bool = False) -> Path:
    teams_dir = teams_dir or TEAMS_DIR
    teams_dir.mkdir(parents=True, exist_ok=True)
    path = teams_dir / f"{team['name']}.yaml"
    if path.exists() and not force:
        raise FileExistsError(f"Team '{team['name']}' already exists ({path}). Pick another name or use --force.")
    header = (f"# {team['title']}: imported from the test's role file. Role prompts are copied word for word;\n"
              f"# tools were chosen from each role's description (edit if needed).\n")
    path.write_text(header + yaml.safe_dump(team, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    return path


def optional_llm() -> Any:
    """The LLM is only needed for role files in an unusual format; importing works without an API key."""
    try:
        from .llm import make_llm_client
        from .settings import load_settings
        return make_llm_client(load_settings().llm)
    except Exception:
        return None


def import_team(source: str | Path, name: str | None = None, llm: Any = None, force: bool = False,
                teams_dir: Path | None = None) -> tuple[dict[str, Any], Path]:
    team = build_team(read_team_source(source), llm=llm, name=name)
    return team, write_team(team, teams_dir=teams_dir, force=force)
