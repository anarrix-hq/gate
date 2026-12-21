---
name: lock-review
description: Present the project's whole DECISIONS.md ledger for the user to audit - every locked, settled and pending decision in compact tables, with flags for stale or contradicted entries. Use whenever the user types /lock-review, asks what has been decided, wants to review or audit decisions, or asks which decisions are still open. Also propose it when a session is about to make a major change of direction, so the user sees the standing decisions before they are touched.
---

# Review the decisions ledger

A periodic audit keeps the ledger true: the user promotes, demotes or strikes entries while they are all in view, instead of discovering a stale decision in the middle of a build.

## The flow

1. **Read `DECISIONS.md`** at the project root. If it does not exist, say so and offer the `lock` skill to start one.
2. **Present three compact tables**, Locked, Settled and Pending, one row per entry: title, date, one-line decision. Full entries stay in the file; the review is a summary to scan.
3. **Flag, only where there is evidence:**
   - **Staleness**: entries whose "Embodied in" files have changed materially since the entry's date. Where the project is under version control, check the files' history after that date. Where it is not, compare the entry with the current text of the file and say the check was by reading only.
   - **Contradictions**: entries that recent documents appear to contradict. Quote the conflicting line and name its file.
   - **Overbroad scopes**: Scope lines that have quietly come to cover more than the original decision did.
   - **Tier candidates**: settled entries the user has repeatedly reaffirmed, and pending items that later documents already treat as decided. Present these as options. Never act on them unprompted.
4. **Collect verdicts in one pass.** Ask for promote, demote, strike or leave on each flagged item, together rather than one question at a time, as selectable options where the surface has a question tool. Apply the verdicts through the `lock` and `unlock` skills: a draft shown before any write, history never erased.
5. **Close with counts**: how many locked, settled and pending, and what changed in this review. Update the ledger's single "Last reviewed:" line in place, adding it under the title if it is not there.

On a large ledger, the staleness checks can be handed to a subagent, with its findings reviewed before they are shown.
