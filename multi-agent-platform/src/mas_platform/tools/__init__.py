"""Tool implementations agents use to act on the external world."""
from .files import AppendFile, CopyFiles, DeleteFile, ListFiles, ReadFile, SearchFiles, UpdateFile, WriteFile
from .gateway import Tool, ToolContext, ToolGateway
from .git import GitCommit, GitPull, GitPush, GitTag
from .python_exec import RunPython, RunTests
from .search import FetchUrl, WebSearch


def default_tools() -> list[Tool]:
    return [
        ReadFile(), WriteFile(), UpdateFile(), AppendFile(), DeleteFile(), ListFiles(), SearchFiles(), CopyFiles(),
        RunPython(), RunTests(), WebSearch(), FetchUrl(), GitCommit(), GitTag(), GitPull(), GitPush(),
    ]


__all__ = ["Tool", "ToolContext", "ToolGateway", "default_tools"]
