# Next step, waiting and the log

## Next step

```
gate.py next "<item>" "<text>"
```

This overwrites the item's Next step in the agenda and, for a linked item, the board's Next Action. It always holds the single current answer to "what is the next physical action here?" and is never appended to; history belongs in the log.

## Waiting

When an item is blocked:

```
gate.py next "<item>" --waiting "<who or what>"
```

That writes `WAITING(<today>): <who or what>`, so the date the wait began stays visible and the `project-review` skill can report how long it has been. Replace it with a normal next step the moment the block lifts.

## The log: things that happened

```
gate.py log "<item>" "<what happened>" [--pointer "<where the substance is>"]
```

This appends an entry to the project's `Log.md` in the vault and, for a linked item, posts it as a comment on the issue.

A log entry is one dated fact about the past, in one to three sentences. It never states a ruling, a plan or a next step, because each of those already has one home and a second copy would drift:

| What it is | Where it goes | In the log |
|---|---|---|
| Something that happened: a test result, a delivery, a reply, a failure, a completed check | The log | The entry itself |
| A decision | `DECISIONS.md`, through the `lock` skill | At most a pointer: "Decision recorded: <title>" |
| A plan or a report | `PLAN.md`, or its own file | At most a pointer to the file |
| A next step | `next` | Nothing |
| A gate change | `move`, which carries its own note | Nothing |

Examples of entries: "Ran the installer on a clean Windows machine. It stopped at the Python step with a missing-path error." "Contractor delivered the first draft of the brand guide." "Security check for December done: dependencies scanned, no findings."

**You propose; the user approves.** When something loggable happens in a session, show the entry's wording and write it on their okay. Do not wait to be asked, and do not write it unseen. If what they ask you to log reads as a decision, say so and offer to record it in the ledger instead. Maintain is where this matters most: the recurring error reviews and security checks have no other record.

Never write a log entry, in the vault or on an issue, that the user has not seen.
