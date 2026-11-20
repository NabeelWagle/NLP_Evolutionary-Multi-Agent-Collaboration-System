"""HTML only when the human asks for it or approves it; PDF/Word/PPT/Excel never (constraint 2.4)."""
from __future__ import annotations

import pytest

from mas_platform.sandbox import SandboxManager
from mas_platform.sandbox.formats import requested_formats
from mas_platform.tools import ToolContext, ToolGateway, default_tools


class Human:
    """Records approval questions and answers yes/no."""

    def __init__(self, yes: bool):
        self.yes, self.asked = yes, []

    def approve(self, agent_id, action, channel=None):
        self.asked.append(action)
        return self.yes

    def ask(self, agent_id, question, channel=None):
        return ""


def make(settings, yes=True, request="Write a short report"):
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    sb.begin_request(request)
    human = Human(yes)
    return ToolContext("coder", sb.workspace("coder"), sb, settings, human), human


def dispatch(ctx, name, **args):
    g = ToolGateway(default_tools())
    return g.dispatch(ctx, name, args, g.names())


@pytest.mark.parametrize("text,asked", [
    ("Deliver it as HTML slides that can be opened in a browser.", True),
    ("Build a small web page for the club", True),
    ("Please make a website", True),
    ("Build a usable meeting room booking system", False),
    ("Write a report in markdown", False),
])
def test_requested_formats(text, asked):
    assert bool(requested_formats(text)) is asked


def test_html_allowed_without_asking_when_the_human_requested_it(settings):
    ctx, human = make(settings, yes=False, request="Deliver it as HTML slides that can be opened in a browser.")
    assert dispatch(ctx, "write_file", path="slides.html", content="<html>1</html>").ok
    assert human.asked == []


def test_html_not_requested_asks_once_then_is_allowed_for_the_request(settings):
    ctx, human = make(settings, yes=True)
    assert dispatch(ctx, "write_file", path="app.html", content="<html>app</html>").ok
    assert len(human.asked) == 1 and "Allow HTML for this task?" in human.asked[0]
    assert dispatch(ctx, "write_file", path="help.html", content="<html>help</html>").ok
    assert len(human.asked) == 1                      # approved once for this request
    ctx.sandbox.begin_request("next task")            # a new request starts without the approval
    assert dispatch(ctx, "write_file", path="other.html", content="x").ok and len(human.asked) == 2


def test_html_declined_means_no_file_and_use_markdown(settings):
    ctx, human = make(settings, yes=False)
    out = dispatch(ctx, "write_file", path="app.html", content="<html>app</html>")
    assert not out.ok and "Markdown" in out.error
    assert not (ctx.workspace / "app.html").exists()
    assert dispatch(ctx, "write_file", path="app.md", content="# app").ok


def test_editing_an_existing_html_file_needs_no_new_approval(settings):
    ctx, human = make(settings, yes=False)
    (ctx.workspace / "booking.html").write_text("<html>v1</html>")
    assert dispatch(ctx, "update_file", path="booking.html", old="v1", new="v2").ok
    assert dispatch(ctx, "write_file", path="booking.html", content="<html>v3</html>").ok
    assert human.asked == []


def test_html_named_in_an_answer_counts_as_asked(settings):
    ctx, human = make(settings, yes=False)
    ctx.sandbox.note_human_text("Yes, please make it a web page.")
    assert dispatch(ctx, "write_file", path="page.html", content="<html></html>").ok and human.asked == []


@pytest.mark.parametrize("path", ["report.pdf", "brief.docx", "deck.pptx", "sheet.xlsx"])
def test_proprietary_formats_refused_even_if_asked(settings, path):
    ctx, human = make(settings, yes=True, request=f"Please give me {path}")
    assert not dispatch(ctx, "write_file", path=path, content="x").ok


def test_code_that_creates_html_asks_and_removes_it_on_deny(settings):
    ctx, human = make(settings, yes=False)
    out = dispatch(ctx, "run_python", code="open('chart.html','w').write('<html></html>')")
    assert not out.ok and "removed" in out.error and not (ctx.workspace / "chart.html").exists()
    assert human.asked and "Allow HTML" in human.asked[0]


def test_code_that_creates_requested_html_is_fine(settings):
    ctx, human = make(settings, yes=False, request="make an HTML dashboard")
    out = dispatch(ctx, "run_python", code="open('chart.html','w').write('<html></html>')")
    assert out.ok and (ctx.workspace / "chart.html").exists() and human.asked == []
