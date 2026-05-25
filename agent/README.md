# Arth agent definitions

This directory holds the deployable definition of the Arth agent. It is the source of truth for what gets installed into `~/.kiro/agents/` by `scripts/install_arth_agent.py`.

## Layout

```
agent/
├── arth/                    # production agent (installed on prod)
│   ├── agent.json           # template; sentinel values resolved at install
│   ├── customInstructions.md
│   └── skills/              # Kiro skills (SKILL.md files in subfolders)
└── arth-test/               # test/beta agent (installed on beta)
    ├── agent.json
    ├── customInstructions.md
    └── skills/
```

The two trees are intentionally separate. Beta runs `arth-test`; prod runs `arth`. Changes to `arth-test` can be tested on beta before being mirrored into `arth`.

## Install-time substitutions

`agent.json` carries sentinel values for environment-specific fields. The installer resolves them:

| Sentinel | Replaced with |
|----------|---------------|
| `__FROM_FILE__` (in `customInstructions`) | Contents of `customInstructions.md` |
| `__PYTHON_PATH__` | Absolute path to the Python interpreter (project venv preferred) |
| `__DB_PATH__` | Absolute path to the local SQLite DB (overridden by `DATABASE_URL` at runtime) |

The `resources` field (for Kiro skills) will be added in a follow-up step once skills are introduced. Skills go under `agent/<agent-name>/skills/<skill-name>/SKILL.md`.

## Adding a skill

Create a new folder under `agent/<agent-name>/skills/` with a `SKILL.md` file. The file starts with YAML frontmatter (`name`, `description`) followed by markdown instructions. See [Kiro skills docs](https://kiro.dev/docs/cli/skills/).

```
agent/arth-test/skills/recommend-mutual-funds/
└── SKILL.md
```

After adding or editing skills, re-run the installer to refresh the agent config:

```bash
python scripts/install_arth_agent.py arth-test
```

## Install

```bash
python scripts/install_arth_agent.py arth         # → ~/.kiro/agents/arth.json
python scripts/install_arth_agent.py arth-test    # → ~/.kiro/agents/arth-test.json
```

The installer is idempotent — re-running with no changes exits zero without writing.
