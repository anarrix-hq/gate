---
name: setup
description: First-run setup for the gate plugin, and later changes to it. Use when the user asks to set up gates, get started, make or connect a GitHub project board, choose or move the vault folder, change their item types, or check whether setup is complete. Also use when the session-start note says gate setup is incomplete, or a gate command reports that no vault folder has been chosen or that the board cannot be read. Checks for Python and the GitHub CLI, then walks the user through each step.
---

# Setting up gates

Walk the user through this once per machine. Go one step at a time, say what each step will create before doing it, and wait for their yes on anything that makes something outside this machine (a board, a repository). Offer fixed-answer questions as selectable options where the surface has a question tool.

All commands are `python "${CLAUDE_PLUGIN_ROOT}/skills/gate/scripts/gate.py" <command>`, shortened below to `gate.py <command>`; use `python3` where that is what the machine has.

## 1. See where things stand

Run `setup-check`. It only reads. Each line is `ok`, `optional`, `TODO` or `FIX`. Tell the user in plain words what is ready and what is not, then work through the rest of this page for whatever is not.

If Python itself is missing the check cannot run: the script and the hooks need Python 3.8 or later with nothing extra installed. Tell the user to install it from python.org or their package manager, then start again.

## Git Bash, on Windows only

The plugin's hooks are what ask the user before a file changes ahead of its gate. On Windows they run in Git Bash. `setup-check` says whether it is installed. If it is not:

1. Tell the user what is missing and what it means: until Git Bash is installed the hooks do not run, so nothing stops an out-of-bounds edit. Everything else works.
2. Say what installing it does: it adds Git for Windows, a free program of about 300 MB that includes Git Bash. Ask for their yes.
3. On their yes, give them this to run, since an installer may ask for administrator approval that only they can give: `winget install Git.Git`. If `winget` is not available, they download the installer from https://git-scm.com/download/win and accept its defaults.
4. They restart Claude Code. Run `setup-check` again and confirm Git Bash is found.

If they decline, carry on with setup and tell them once that the hooks are off until it is installed. macOS and Linux need nothing here.

## 2. Choose the vault folder

The vault is a folder of markdown notes: a ledger of every item's gate, and a record, log and index per project. Ask where it should live. Good choices are a folder inside an existing notes vault (Obsidian or similar) or a new folder in their home directory. Then:

```
gate.py setup --vault "<folder>"
```

This writes the settings file at `~/.claude/gate.json`, creates the folder, and puts a `Configuration.md` in it. It can be re-run at any time to change one value; values not given are kept, and an existing `Configuration.md` is left alone.

`Configuration.md` holds the user's **types**: what kind of work an item is. It starts with internal, client and shared. Show them the list and ask whether it suits how they sort their work; if not, edit the bullets under "Types" to their wording now, before any board is made. The first one listed is the default for new items.

## 3. Decide about GitHub

Ask whether they want a GitHub project board kept in step with the markdown. Explain the trade in a sentence: the board gives a visual, shareable view and an issue per item with its history as comments; it needs a GitHub account and the `gh` command. Markdown-only works fully without it, and a board can be added later.

If they do not want it, skip to step 7.

## 4. Check GitHub is ready

`setup-check` already reported this. Fix what it found, in this order. The user runs these themselves, because they open a browser sign-in; give each as a command to run and wait until they say it is done.

| Check says | The user does |
|---|---|
| gh is not installed | Installs the GitHub CLI from https://cli.github.com (or `winget install GitHub.cli`, `brew install gh`, or their package manager), then opens a new terminal |
| gh is installed but not signed in | `gh auth login` |
| the sign-in lacks the 'project' permission | `gh auth refresh -s project` |

Run `setup-check` again and confirm it shows the account they expect. If they have more than one GitHub account, say which one is signed in and ask if it is the right one before going on. A board is made under, and read with, whichever account is signed in at the time.

## 5. Choose the repository for issues

Every item's issue lives in a repository. Ask which one to use for new issues. A single private repository kept just for tracking is the simplest choice; an existing one also works.

- **Existing repository**: note its name (`<name>`, or `<owner>/<name>` if it belongs to someone other than the board's owner).
- **New repository**: say that this creates a repository on their account and whether it will be private, and on their yes run `gh repo create <name> --private --description "Tracking issues for gated work"`. Use `--public` only if they ask for it.

Tell them plainly whether the repository is public or private, since every issue's title, charter and log comments will be as visible as the repository is.

## 6. Make the board

First see what already exists: run `gate.py boards` (add `--owner <organization>` for an organization). Then:

- **No boards yet**: ask what to call the new one, and whether it belongs to their own account or to an organization.
- **One or more boards exist**: show the list, with numbers and titles, and ask which to do: use one of them, or make a new one. Never pick for them, and never assume the newest or the only one is meant. If they choose an existing board, use `--board-project <number>` as described below.

Gate works with one board at a time. Its number and its name are saved in the settings file, and every message about the board uses that name, so the user can always see which board was written to.

To make a new board, on their yes:

```
gate.py board-setup --title "<board name>" --repo <repository> [--owner <organization>]
```

This creates a GitHub project, adds the four fields gate uses, and saves the board in the settings file:

| Field | Kind | Values |
|---|---|---|
| Gate | Single select | Explore, Discuss, Capture, Plan, Execute, Maintain, Park, Retire, Close |
| Priority | Single select | Now, Soon, Later |
| Type | Single select | The types in `Configuration.md` |
| Next Action | Text | The item's single current next step |

To use a project they already have instead, pass `--board-project <number>` in place of `--title`; fields that are missing are added and existing ones are left alone. If an existing field lacks some options, the command says which, and the user adds them on the board by hand. To change the types later, edit `Configuration.md` and make the same change to the Type field on the board; `setup-check` reports any difference.

Two things cannot be done from here; give them to the user as optional finishing touches on the board's page:

- Add a view with the **Board** layout and set its columns to the **Gate** field, to see items by gate.
- A new project is private. Its visibility is under the project's Settings if they want to share it.

If `board-setup` says the title is already in use, it has created nothing: show the user the board it found and ask whether to use that one or pick another name.

If `board-setup` stops with a permission error, the sign-in almost always lacks the `project` permission: go back to step 4.

## 7. Register the first project

In a project folder:

```
gate.py init [--name "<name>"]
```

This creates `AGENDA.md`, `PLAN.md` and `DECISIONS.md` at the project root where they are missing, and registers the project in the vault. If the folder already has an `AGENDA.md` with items, each gets a baseline row in the record.

If the user also has work that belongs to no folder, ask which folder should hold its agenda, then run `gate.py setup --general "<folder>"` and `gate.py init --project "<folder>"`.

## 8. Confirm

Run `setup-check` once more; it should end with "Setup is complete." Then tell the user:

- The hooks take effect in new sessions, not the current one.
- In a project with an `AGENDA.md`, they will be asked before a work file changes when no item is at Execute or Maintain. That is the discipline working, not an error.
- How to open their first item: tell you what it is, and it starts at Explore.

## Changing things later

- Move the vault: move the folder, then `gate.py setup --vault "<new folder>"`.
- Stop using the board: `gate.py setup --no-board`. Nothing on GitHub is deleted; the markdown carries on.
- Point at a different board or repository: `gate.py boards` to see the choices, then `gate.py setup --owner <owner> --board-project <number> --repo <repository>`, then `setup-check`. Nothing is moved between boards. Run `gate.py board-check --all` afterwards: it lists linked items that are not on the new board, and the user decides which to add there.
- The board was renamed on GitHub: `setup-check` notes it; `gate.py setup --board-title "<new name>"` updates the saved name.
