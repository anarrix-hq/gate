---
name: gate
description: Run a gate discipline for the user's projects - every agenda item sits at one gate (Explore, Discuss, Capture, Plan, Execute, Maintain, with Park, Retire/Archive and Close reachable from anywhere) and the gate says what work is in bounds. Use whenever the user types /gate, moves, skips, parks, retires, archives, closes or reopens an agenda item, asks what gate something is at or what a gate allows, opens a new item, or locks a session to a gate. Also use at the start of work in any project that has an AGENDA.md, before touching its files, and whenever an item's priority, next step, log entry or board issue comes up. Every gate change goes through this skill's script so the agenda, the gate record, the vault and the board never disagree.
---

# Gates

Each agenda item sits at exactly one gate. The gate says what kind of work is in bounds for that item right now, so the user can talk an idea over without it quietly turning into a build, and so a build stays inside the plan they approved. The discipline only works if the gate on record is the gate actually in force, which is why transitions are the user's alone and why one script writes every copy of the record.

If the session-start note says setup is incomplete, or a command reports that no vault folder has been chosen, use the `setup` skill before anything else.

## The gates

| Gate | What it is for | What may be written |
|---|---|---|
| **Explore** | Play with an idea, talk it over | Record only |
| **Discuss** | Investigate in depth, trade-offs included | Record only |
| **Capture** | Slated to be planned later; what was decided is recorded | Record only: ledger, agenda, notes |
| **Plan** | The plan or spec | Record, plus the plan or spec |
| **Execute** | Build, within the plan | Work files |
| **Maintain** | Keep a built thing working for present use: small incremental updates, reviewing for errors, security checks on a regular cadence | Work files, in small increments |

Reachable from any gate:

| Gate | Meaning |
|---|---|
| **Park** | On hold, to revisit later |
| **Retire** (also called **Archive**; the two words mean the same gate) | It was at Execute at some point and is now being closed. It stays referenced as an archive, and it may still need working with, so it can come back (to Maintain, for instance) |
| **Close** | Either it was decided not to act on it, or it is being closed with more finality than Retire. Kept for history |

Write "Retire" in the files whichever word the user chose. There is no Done gate: a finished build moves to Maintain if it stays in use, Retire if it is being shelved but may be needed again, or Close if it is over for good. An idea that was never built and is being dropped goes to Close, not Retire; if the user retires an item that never reached Execute, carry out the move and mention that Close is the gate for work not acted on.

**Maintain is not a second Execute.** Its point is keeping the product functional as it is, not generating a new one. If a maintenance request grows into a new feature or a redesign, say so and suggest it be opened as its own item at Explore or Plan rather than absorbing it.

## Two bright lines

1. **No work-file changes for an item before Execute.** Explore, Discuss and Capture write only the record; Plan writes only the plan or spec. Record means `AGENDA.md`, `DECISIONS.md`, notes, and the vault. Plan means `PLAN.md`, `specs/`, `plans/`.
2. **Only a transition the user makes, naming its item, counts.** A bare "yes" moves nothing. A work order is not a transition. Nothing moves by inference, and completion is the user's call, including when Execute is finished.

Messages that tangle a decision, a transition and a build are unbundled in that order: the decision drafted and shown (the `lock` skill), then the transition, then the build. Small untracked ad-hoc work is authorized by the instruction itself and needs no item.

## Skipping gates

The user may move an item to any gate from any gate. Two skips get a warning first, because they are the ones that tend to cost later:

- **Skipping Plan**: an item goes to Execute or Maintain without ever having been at Plan. There is then no agreed plan for the work to stay within.
- **Skipping to Maintain before Execute is complete**: the item never reached Execute, or it is at Execute with plan steps still open. There is then no finished thing to maintain.

The script detects both and refuses to write until told the warning was given (exit code 3, nothing changed). When that happens: state the warning in chat in a sentence or two, specific to this item, then carry out the transition in the same turn with `--ack-skip`. The warning informs; it is not a veto and not a request for a second yes, since the user already made the transition. If on reading it they reverse, move the item back.

Use judgment for what the script cannot see: if an item moves from Execute to Maintain and you know work in the plan is unfinished, say so even if no checkbox shows it.

## Carrying out a transition

Everything goes through one script so the places a gate lives cannot drift apart. From the project folder (use `python3` where that is the command the machine has):

```
python "${CLAUDE_SKILL_DIR}/scripts/gate.py" move "<item>" <gate> [--next "<next step>"] [--note "<why, in the user's words>"] [--priority <Now|Soon|Later>]
```

That call rewrites the item's row in `AGENDA.md`, appends the change to the project's gate record, regenerates the gate ledger and the project index in the vault, and creates `PLAN.md` or `DECISIONS.md` at the project root if either is missing. If a board is configured it then updates the board. Then announce the transition in chat in one line: item, from, to. Announcement and write happen in the same turn.

What the script's exit codes ask of you:

| Code | Meaning | Do |
|---|---|---|
| 3 | A skip warning; nothing changed | Warn, then re-run with `--ack-skip` |
| 4 | The agenda disagrees with the record or the board | Show the user both and ask which is right |
| 5 | Input needed; nothing changed | Ask for what it names (a priority, a charter), then re-run with it |
| 6 | Markdown written, board update failed | Say so plainly; read `references/board.md` for the retry |

**Priority is asked on entering Discuss**, the moment an idea starts costing real attention. When the script stops with code 5 for a priority, ask: **Now**, **Soon** or **Later**, and re-run with `--priority <their answer>`, or `--priority none` if they decline to rank it. Do not pick for them, and do not pass `none` to get past the prompt.

## Commands

Add `--project "<folder>"` when not in the project folder.

| Command | Use |
|---|---|
| `status` / `status --all` | Current gates for this project, or every registered project |
| `add "<item>" --gate <gate> --next "..." [--priority ...]` | Open a new item. New items start at Explore unless the user names a gate |
| `move "<item>" <gate>` | A transition, as above |
| `priority "<item>" <Now\|Soon\|Later\|none>` | Set or clear an item's priority, at any gate |
| `init [--name "<name>"]` | Register a project in the vault; create `AGENDA.md`, `PLAN.md`, `DECISIONS.md` where missing |
| `sync` / `sync --all` | Refresh the vault notes; report any drift (exit 4). Run it after changing `PLAN.md` or `DECISIONS.md` |
| `sync --adopt` | Record `AGENDA.md`'s gates as they stand, after the user confirms they are right |

An item name may be given in part if the part is unique. If the script says a name is ambiguous, ask which item is meant rather than guessing. Work that has no folder of its own goes in the agenda of the general project folder shown by `setup-check`; pass it as `--project`.

**Do not hand-edit the Gate, Priority or Board columns** of `AGENDA.md`. Other cells may be edited by hand.

## Where the rest is

Read these only when the work calls for them:

| For | Read or use |
|---|---|
| Anything about the GitHub board: an item's issue, its charter or type, closing and reopening, a failed board update, board commands | `references/board.md` |
| Setting a next step, marking an item as waiting, or logging something that happened | `references/tracking.md` |
| First-run setup, the settings file, making a board, changing the vault or types | the `setup` skill |
| Recording, reopening or auditing a decision in `DECISIONS.md` | the `lock`, `unlock` and `lock-review` skills |
| A summary of everything tracked | the `project-review` skill |

The files this skill keeps: `AGENDA.md` at the project root is the source of truth for each item's gate, priority and next step. The vault (a plain markdown folder that opens in Obsidian as it is) holds `Gate Ledger.md` for all projects and, per project, an append-only `Gate Record.md`, a `Log.md` and a generated `Index.md`. Generated notes are overwritten on every sync; the gate record is only ever appended to.

## Locking a session to a gate

`/gate lock <gate>` holds this session inside one gate's bounds whatever the items say; `/gate unlock` releases it. This is a session lock and has nothing to do with locking a decision, which is the `lock` skill. Use the Write tool to put `{"gate": "<Gate>"}` (or `{"gate": null}` to unlock) in the session-lock file. The session-start note gives that file's path; without it, the path is `~/.claude/state/gate/${CLAUDE_SESSION_ID}.json`. While locked, work within that gate even where an item sits further along.

## Asking the user

Several steps end in a question with a fixed set of answers: a priority, a type, which of two records is right, whether proposed wording is approved. Offer those as selectable options with the question tool where the surface has one, recommendation first, and in plain text where it does not.

## The hooks

The plugin registers three hooks:

- **Session start**: in a project with an `AGENDA.md`, reports each item's gate, a missing `PLAN.md` or `DECISIONS.md`, and the session-lock file path. Read it before working.
- **Before an edit**: when a work file is about to change and no item is at Execute or Maintain (or a plan file and none has reached Plan), the user is asked to allow it. That prompt is theirs to answer, not something to route around: do not retry the same write through the shell.
- **After `AGENDA.md` changes**: checks the gate names and flags hand edits.

The hooks are a backstop, not the discipline. They see files, not items: once any one item is at Execute, they allow every work file in the project, so keeping a build to its own item and its own plan is still on you. They do not see writes made through shell commands.

## Boundaries

- Never record a transition the user did not make in this conversation, naming the item.
- Never pass `--ack-skip` without having put the warning to the user first.
- Never pass `--priority` with a value the user did not give.
- Never edit or delete rows of a gate record.
