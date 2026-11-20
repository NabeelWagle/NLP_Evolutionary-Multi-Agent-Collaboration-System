"""Which file formats agents may produce (project constraint 2.4).

- Documents are Markdown (.md) or plain text (.txt); code uses its normal source format (.py, .js, ...).
- Complex proprietary formats are never produced: BLOCKED is refused everywhere.
- HTML is produced only when the human asked for it in the current request, or when the human approves it
  because the task can't be done in .md/.txt (e.g. slides shown in a browser, an interactive app).
"""
from __future__ import annotations

import re
from pathlib import Path

UNSUPPORTED_DOCUMENT_EXTENSIONS = frozenset({
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt",
})
BLOCKED = UNSUPPORTED_DOCUMENT_EXTENSIONS
ON_REQUEST = frozenset({".html", ".htm"})

# the human names the format: "HTML slides", "a web page", "a website", "opened in a browser"
_ASKS_FOR_HTML = re.compile(r"\bhtml?\b|\bweb ?pages?\b|\bwebsites?\b|\bin (?:a|the|any|your) (?:web )?browser\b",
                            re.I)


def unsupported_document_extension(path: str | Path) -> str | None:
    """The extension if it is never allowed (PDF, Word, PowerPoint, Excel ...), else None."""
    suffix = Path(path).suffix.lower()
    return suffix if suffix in BLOCKED else None


def on_request_extension(path: str | Path) -> str | None:
    """The extension if it needs the human's request or approval (HTML), else None."""
    suffix = Path(path).suffix.lower()
    return suffix if suffix in ON_REQUEST else None


def requested_formats(text: str) -> set[str]:
    """Formats the human explicitly asked for in this text."""
    return set(ON_REQUEST) if _ASKS_FOR_HTML.search(text or "") else set()
