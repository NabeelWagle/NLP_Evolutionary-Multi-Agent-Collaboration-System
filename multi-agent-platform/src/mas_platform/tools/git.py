"""Version-control tool: commit and push from an agent workspace.

Teammate extension. Leave this unregistered until it exists. Pushing needs a
human approval step and a token that is not stored in the repo.

Expected signature:

    def run(sandbox, arguments) -> str

arguments: {"message": "commit message", "paths": ["optional relative paths"]}.
Commit only files inside that agent's sandbox. Do not force-push, and do not
read or print the token.
"""
