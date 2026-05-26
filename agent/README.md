# Arth agent definitions

This directory holds the deployable definition of the Arth agent. It is the source of truth for what gets installed into `~/.kiro/agents/` by `scripts/install_arth_agent.py`.

## Layout

```
agent/
├── arth/                    # production agent (installed on prod)
│   ├── agent.json           # template; sentinel values resolved at install
│   ├── soul.md              # identity, format, hard guardrails (always in context)
│   ├── steering/            # always-included project knowledge (.md files)
│   └── skills/              # SKILL.md folders (loaded on description match)
└── arth-test/               # test/beta agent (installed on beta)
    ├── agent.json
    ├── soul.md
    ├── steering/
    └── skills/
```

The two trees are intentionally separate. Beta runs `arth-test`; prod runs `arth`. Changes to `arth-test` can be tested on beta before being mirrored into `arth`.

## Three layers of agent context

Each layer has a different load model. Pick the right one for what you're writing.

| Layer | Always in context? | Holds |
|---|---|---|
| `soul.md` | Yes (kiro `customInstructions`) | Identity, formatting, hard guardrails |
| `steering/*.md` | Yes (kiro `file://` resources) | Persistent product knowledge, conventions |
| `skills/<name>/SKILL.md` | Only when description matches | Per-intent workflows, slash-command shortcuts |

Tools (MCP tool descriptions) and the per-turn payload (identity context) are separate layers handled outside this directory.

### How skill bodies load

The Kiro docs phrase it as "metadata loaded at startup, full content loaded on demand." The mechanism is the built-in `read` tool. When kiro-cli's matcher sees a skill description fit the user's request, it prompts the agent to read that skill's body. Our `agent.json` grants `read` and scopes its `allowedPaths` to `__AGENT_DIR__/**`, so the agent can pull SKILL.md files but cannot browse the rest of the user's filesystem.

If you ever drop the `read` tool from `tools` / `allowedTools`, skills will silently stop working — kiro-cli will know they exist by name, the agent will see the file path, but no tool can load the body. The visible failure mode is the agent trying `web_fetch` on a local path.

## Install-time substitutions

`agent.json` carries sentinel values for environment-specific fields. The installer resolves them:

| Sentinel | Replaced with |
|----------|---------------|
| `__FROM_FILE__` (in `customInstructions`) | Contents of `soul.md` |
| `__PYTHON_PATH__` | Absolute path to the Python interpreter (project venv preferred) |
| `__DB_PATH__` | Absolute path to the local SQLite DB (overridden by `DATABASE_URL` at runtime) |
| `__AGENT_DIR__` | Absolute path to `agent/<name>/` (used inside `resources` globs and `read.allowedPaths`) |

## Adding a skill

Create a new folder under `agent/<agent-name>/skills/` with a `SKILL.md` file. The file starts with YAML frontmatter (`name`, `description`) followed by markdown instructions. See the [Kiro skills docs](https://kiro.dev/docs/cli/skills/).

```
agent/arth-test/skills/recommend-mutual-funds/
└── SKILL.md
```

After adding or editing skills, re-run the installer to refresh the agent config:

```bash
python scripts/install_arth_agent.py arth-test
```

## Adding a steering file

Create a `.md` file directly under `agent/<agent-name>/steering/`. Steering files are always loaded, so keep them focused — one domain per file (e.g. `tool-discipline.md`, `india-finance-style.md`). See the [Kiro steering docs](https://kiro.dev/docs/cli/steering/).

## Install

```bash
python scripts/install_arth_agent.py arth         # → ~/.kiro/agents/arth.json
python scripts/install_arth_agent.py arth-test    # → ~/.kiro/agents/arth-test.json
```

The installer is idempotent — re-running with no changes exits zero without writing.

## What does NOT go in the installer

`scripts/install_arth_agent.py` is plumbing. It reads from `agent/<name>/` and writes to `~/.kiro/agents/`. It carries no agent content.

If you find yourself adding any of the following to the installer, stop and put it in `agent/<name>/` instead:

- Prompt strings, instructions, soul content
- Tool routing rules, response style guidance
- Trusted domain lists for `web_fetch`
- Skill or steering content
- Hardcoded model names, MCP server commands, or environment values that vary per deploy

The reason: when content lives in the installer, you have to re-run the installer to change anything, and edits become Python-string acrobatics. When it lives in `agent/<name>/`, the file is the change — diffs are clean, reviewers see exactly what's in the agent's head.
