from __future__ import annotations

from pathlib import Path

UNSUPPORTED_DOCUMENT_EXTENSIONS = frozenset({
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".html", ".htm",
})


def unsupported_document_extension(path: str | Path) -> str | None:
    suffix = Path(path).suffix.lower()
    return suffix if suffix in UNSUPPORTED_DOCUMENT_EXTENSIONS else None
