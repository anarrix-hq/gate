---
name: lock
description: Record a decision the user has made in the project's DECISIONS.md ledger, either as SETTLED (decided and in force, open to argument again on new evidence) or LOCKED (closed for good, no further argument). Use whenever the user types /lock, says a decision is final, closed or locked, or asks to record a decision. Also offer it when the user clearly closes a decision in conversation ("we're going with X") so it does not live only in chat history. Not for holding a session to a gate, which is /gate lock.
---

# Record a decision

Decisions that live only in chat history get relitigated, re-researched and re-argued, spending the user's time on questions they already answered. The ledger (`DECISIONS.md` at the project root) is the register every session consults before questioning a decision. It has two tiers, deliberately different:

- **SETTLED** is the everyday tier. Decided and in force. New evidence against it may be raised later, and the existing entry is acknowledged when doing so.
- **LOCKED** is closed for good: no further argument, analysis or pushback. It exists so the user can stop a question from being reopened, and it is meant to be used sparingly.

Record SETTLED unless the user explicitly says to lock. Never infer a lock.

## The flow

Nothing is written until the user approves the draft entry, so a recorded decision covers exactly what survived their review, no more and no less.

1. **Identify the decision** from what they said and the surrounding conversation. If several were discussed and it is unclear which they mean, list the candidates and ask.
2. **Draft the entry** in this shape and show it in chat:

   ```
   ### <short title>
   - **Decision:** one or two sentences, in the user's words where they gave them.
   - **Status:** SETTLED <date> (or LOCKED <date>)
   - **Why:** two or three sentences, including the alternatives rejected and why.
   - **Scope:** what this decision covers and what adjacent questions it deliberately
     does not cover.
   - **Embodied in:** links to the files or other work that carry it out.
   ```

   The Scope line is what stops a decision from silently swallowing neighboring open questions. Write it with care.
3. **Wait for their approval of the wording.** They may edit it, narrow the scope, or change the tier. Apply their edits exactly.
4. **Write it** to the matching section of `DECISIONS.md`. If the file is missing, create it from the template below. If the decision was listed under Pending, remove it from there in the same edit.
5. **Confirm** in one line: tier, title, and a link to the file. If the gate plugin's vault is in use, refresh the project index with `python "${CLAUDE_PLUGIN_ROOT}/skills/gate/scripts/gate.py" sync`.

## Template for a new DECISIONS.md

```
# Decisions ledger

The canonical register of this project's decisions. LOCKED = closed by the
user, never argue or reopen. SETTLED = in force, revisitable on new
evidence (acknowledge the entry when doing so). PENDING = awaiting the
user. Consult this file before questioning any decision.

## Locked

## Settled

## Pending
```

## Boundaries

- Never write a LOCKED entry without the user's explicit lock in this conversation.
- Never edit or delete an existing LOCKED entry except through the `unlock` skill at the user's instruction.
- The ledger records decisions; it does not duplicate design content. Two sentences and links, not a design document.
