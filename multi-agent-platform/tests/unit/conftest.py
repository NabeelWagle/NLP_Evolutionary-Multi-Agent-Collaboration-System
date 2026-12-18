import pytest

from mas_platform.llm import LLMResponse, ToolCall
from mas_platform.settings import load_settings


@pytest.fixture
def settings(tmp_path):
    s = load_settings()
    s.runtime.root_dir = str(tmp_path / "runtime")
    s.llm.provider = "mock"
    s.sandbox.backend = "local"  # offline tests never depend on Docker
    return s


def call(name, **args):
    return LLMResponse(content="", tool_calls=[ToolCall(id=f"c_{name}", name=name, arguments=args)])


# Scenario teams are not in git (they are imported locally), so tests build their own copies of the three
# Mid Test teams with the importer, in a temporary config folder.
SCENARIO_TEAMS = {
    "software": ("Software Development Team", [("lead", "Technical Lead"), ("dev", "Software Developer"),
                                               ("qa", "Test Engineer"), ("release", "Release Manager")]),
    "newsroom": ("Newsroom", [("chief_editor", "Editor-in-Chief"), ("reporter", "Reporter"),
                              ("fact_checker", "Fact-Checker"), ("editor", "Editor")]),
    "fund": ("Securities Investment Fund Team", [("fund_manager", "Fund Manager"),
                                                 ("research", "Investment Research Analyst"),
                                                 ("risk", "Risk Manager"), ("marketing", "Marketing Specialist")]),
}


def role_file(title, agents):
    rows = "\n".join(f"| `{aid}` | {role} |" for aid, role in agents)
    parts = "\n\n".join(f"## {role} ({aid})\n\n```text\nYou are the {role.lower()} of this team.\n```"
                        for aid, role in agents)
    return f"# Scenario: {title}\n\n| Agent ID | Role |\n|---|---|\n{rows}\n\n{parts}\n"


@pytest.fixture
def team_cfg(tmp_path):
    """A config folder with system.yaml, agents.yaml and the three scenario teams."""
    import shutil

    from mas_platform.settings import PROJECT_ROOT
    from mas_platform.teams import build_team, write_team
    cfg = tmp_path / "configs"
    cfg.mkdir()
    for name in ("system.yaml", "agents.yaml"):
        shutil.copy(PROJECT_ROOT / "configs" / name, cfg / name)
    for name, (title, agents) in SCENARIO_TEAMS.items():
        write_team(build_team(role_file(title, agents), name=name), teams_dir=cfg / "teams")
    return cfg


@pytest.fixture(autouse=True)
def _fresh_search_state(monkeypatch):
    """web_search caches results and pauses failing backends per process; start each test clean.
    A SerpAPI key in a developer's .env must not change which backend the offline tests expect
    (set to empty, not removed, so loading .env again cannot bring it back)."""
    monkeypatch.setenv("SERPAPI_API_KEY", "")
    from mas_platform.tools import search
    search._CACHE.clear()
    search._SKIP_UNTIL.clear()
    yield
    search._CACHE.clear()
    search._SKIP_UNTIL.clear()
