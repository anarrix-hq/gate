---
name: project-review
description: Give the user a summary of everything they are tracking - every item across all their gated projects, grouped by gate, with what needs their attention. Use whenever the user types /project-review, asks what is on the board, what they are working on, where things stand, what is in progress, what is waiting or stuck, what needs them, or wants a status, overview, rundown or weekly review of their projects. Also use at the start of a planning conversation when they ask what to pick up next. Read-only - it reports and changes nothing.
---

# Project review

The user tracks work as items at gates, in each project's `AGENDA.md` (mirrored into the gate vault) and, if they use one, on a GitHub project board kept in step with it. This skill reads both and tells them, briefly, what exists and what needs them. It is the look across everything; the `gate` skill is what changes things.

## Getting the data

Run, from anywhere:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/gate/scripts/gate.py" review
```

Use `python3` where that is the command the machine has. It prints a markdown report covering every project registered in the gate vault and every item on the board. Add `--stale-days <n>` if the user asks for a different idle threshold than seven days. The command only reads.

The report has two parts:

- **Items by gate**: every item under its gate, with project, priority, next step and board issue.
- **Needs attention**: items waiting on someone or something (with days elapsed), items past Explore with no next step or no priority, items untouched for seven days or more, places where the board and the agenda disagree, board items no agenda links to, and items past Explore that have no board issue.

If the first line says no board is configured, the board-related checks are simply absent; do not mention them. If it says the board was not read, the review is from the markdown alone: say so at the top, with the reason given. If it reports no projects, gates are not set up yet: say so and offer the `gate` skill's setup.

## Presenting it

The user wants to know where things stand without reading a report, so write a summary in chat. Do not paste the raw output.

1. **Lead with the state in one or two sentences**: how many items, across how many projects, and the single most important thing that needs them. If nothing needs attention, say that first.
2. **Needs attention next**, since it is what they can act on. Group it as the report does, and drop empty groups. Give days elapsed for waits and idle items. Where the same item appears in several groups, say it once with all its gaps ("at Execute with no priority and no next step") so they are not reading one name three times.
3. **Then the items by gate**, as one table in gate order: Explore, Discuss, Capture, Plan, Execute, Maintain, Park, Retire, Close. Columns: item, project, priority, next step. Leave out gates with nothing in them. Shorten a long next step to its first clause.
4. **Keep it proportionate**. A handful of items is a short message. With more than about twenty, show the active gates in full and give Park, Retire and Close as counts with the item names on one line each.

Use the item names exactly as they are written, so the user can name one back to move it.

## What not to do

This is a report. Do not move an item, set a priority or next step, fix a disagreement, or create an issue from here, even when the review makes the fix obvious. Those are the user's calls and they go through the `gate` skill. Do not recommend which item to work on unless asked.

If the review turns up something with a small set of possible fixes, such as a disagreement between the board and the agenda, you may end by asking what they want done. Offer that as selectable options where the surface has a question tool, and in plain text where it does not. One question at most; the review itself is the point.
