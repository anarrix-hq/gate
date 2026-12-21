# gate

> The edition that ships its tools as Python scripts. The edition with no shipped program, where Claude writes the tools at setup, is [gates](https://github.com/anarrix-hq/gates). They do the same job; install one.

A gate discipline for work you do with Claude Code. Every item you track sits at exactly one gate, and the gate says what kind of work is in bounds for it right now. An idea can be talked over without quietly turning into a build, and a build stays inside the plan you approved.

## The gates

| Gate | What it is for |
|---|---|
| Explore | Play with an idea, talk it over |
| Discuss | Investigate in depth, trade-offs included |
| Capture | Slated to be planned later; what was decided is recorded |
| Plan | The plan or spec |
| Execute | Build, within the plan |
| Maintain | Keep a built thing working: small updates, error review, regular security checks |

Reachable from any gate: **Park** (on hold), **Retire** or **Archive** (built, now shelved, kept for reference), **Close** (decided against, or over for good).

Two rules do most of the work. No work file changes for an item before it reaches Execute. And only you move an item, by naming it: a bare "yes" moves nothing.

## What it keeps

- **`AGENDA.md`** at each project's root: one row per item with its gate, priority and next step. This is the source of truth.
- **`PLAN.md`** and **`DECISIONS.md`** at each project's root, created if missing.
- **A vault folder** of plain markdown (it opens in Obsidian as it is): a ledger of every item's gate across all projects, and a gate record, a log and an index per project.
- **Optionally, a GitHub project board**: one issue per item from Discuss onward, with Gate, Priority, Type and Next Action fields, each gate change logged as a comment, and the issue closed at Retire or Close. Markdown is always written first; the board follows.

## What is in the plugin

Six skills, each loaded only when it is needed:

| Skill | What it does |
|---|---|
| `gate` | The gates and their rules; moving, skipping (with a warning before skipping Plan), priorities, next steps, the log, session locks |
| `setup` | First-run setup and later changes: the vault, your item types, the optional board |
| `lock` | Record a decision in `DECISIONS.md` as Settled, or as Locked when you say so |
| `unlock` | Demote or reopen a recorded decision, keeping its history |
| `lock-review` | Audit the decisions ledger, with flags for stale or contradicted entries |
| `project-review` | A read-only summary of everything you are tracking and what needs you |

And three hooks: a note of each item's gate at session start; a prompt before a work file changes ahead of its gate; a check after `AGENDA.md` is edited. In a folder with no `AGENDA.md` they do nothing.

## Requirements

- Python 3.8 or later, as `python3` or `python`. Standard library only.
- On Windows, Git for Windows (Git Bash), which the hooks run in. Setup checks for it and walks you through installing it if it is missing.
- On Windows, Git Bash or PowerShell 7, for the hooks.
- Optional, for the board: the [GitHub CLI](https://cli.github.com) (`gh`), signed in, with the `project` permission.

## Setup

After installing, ask Claude to "set up gates". It checks what is in place, asks where your vault should live, and, if you want a board, checks `gh`, helps you choose a repository for issues, and creates the board with its fields. Nothing is created on GitHub without your yes.

To see the state of setup at any time, ask for a setup check. Settings are kept in `~/.claude/gate.json`, and your own list of item types in `Configuration.md` in the vault.

## Privacy

Everything stays in your own files and, if you use the board, your own GitHub account. Issues are as public or private as the repository you choose for them. The plugin sends nothing anywhere else, and nothing to Anarrix.

Anarrix's [privacy policy](https://anarrix.com/privacy/) and [terms of use](https://anarrix.com/terms/) cover the software it publishes.

## Install

From a marketplace that lists it:

```
/plugin install gate --marketplace anarrix-hq/gate
```

To try it from a local copy: `claude --plugin-dir <path to this folder>`.

## Licence

MIT. See `LICENSE`.
