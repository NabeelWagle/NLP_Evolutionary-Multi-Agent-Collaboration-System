# Teams

Scenario teams live here as `<name>.yaml`. They are **not** in git: each person creates the team for the test
case they run by importing its role file, and the file stays on their machine.

```bash
.venv/bin/mas import-team "path/to/scenario_folder" --name lab     # or: web UI sidebar > Import a team
```

The importer copies agent ids, roles and prompts word for word, makes the first agent the coordinator and picks
tools per role. Edit the YAML if a role needs another tool. Format and fields: `docs/architecture.md` §2.
Only the general team (`configs/agents.yaml`) ships with the repository.
