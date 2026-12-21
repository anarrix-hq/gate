# The GitHub board

Optional. The board is the GitHub project named in the settings file (`"board": {"owner": ..., "project": ..., "title": ..., "repo": ...}`). If none is configured the script says "No board configured" and skips all of this; tracking is then markdown only.

An agenda item is tied to its issue by a Board cell in `AGENDA.md` holding `<repo>#<number>`, such as `tracker#9`. Items without one are tracked in markdown only, which is normal for a project's smaller items.

The markdown is always written first and is the source of truth. On a linked item, `move` then sets the issue's Gate field and logs the change as a comment; it also overwrites the board's Next Action when `--next` is given, and sets Priority when `--priority` is given.

## Which board

One board is in use, named in the settings file by number with its title saved beside it; the session briefing and every board message name it. If the user refers to a board by a different name, or asks to track something on another board, do not guess: run `gate.py boards`, show them what exists and which is in use, and ask. Switching boards is a setup change (see the `setup` skill), never a side effect of a gate move.

## Commands

| Command | Use |
|---|---|
| `board-link "<item>" <repo>#<number>` | Tie an item to its existing issue. Changes nothing on the board; reports if the two disagree (exit 4) |
| `board-check` / `board-check --all` | Read-only comparison of linked items with the board |
| `board-push "<item>"` | Set the board's Gate, Priority and Next Action to what the record says, with a comment. Use after a failed update, or to clear a reported difference once the user has said the record is right |
| `board-create "<item>" --charter "..."` | Create the issue for an item that has reached Discuss but has none; also the retry after a failed creation |

## When a board update fails (exit 6)

The markdown is correct and the board is not. Tell the user plainly that the board update failed and why, then retry with `board-push` (or `board-create` if it was the issue's creation that failed) rather than repeating the move.

## The issue is created at Discuss, never at Explore

An item at Explore is only an idea and has no issue. The first time an item arrives at Discuss or any later gate without one, the script creates the issue, adds it to the board, links it in the Board column, and sets Gate, Type, Priority and Next Action.

It needs a **charter** for the issue body: one short paragraph saying what the item is and why it exists, stable enough that it will not need rewriting as work proceeds. The script stops with exit code 5 until it has one. Draft the charter from the conversation, show it to the user, and pass the wording they approve as `--charter "..."`. If they say this item should have no issue, pass `--no-issue`.

An issue is as public or private as its repository. Before the first issue is created in a repository, tell the user which it is.

## Type

Types come from the user's own list in `<vault>/Configuration.md`. The first type listed is the default and needs no question. If the item looks like it belongs to another type, for instance work shared with a client or a collaborator when the default is an internal one, say so and ask which of their types applies before creating; pass it as `--type`. Do not pick a non-default type yourself.

To add or rename a type, the user edits that file, or asks you to. A board's Type field has to be given the same option by hand; `setup-check` reports any difference.

## When the issue closes

Moving a linked item to **Retire** or **Close** closes its issue. Retire closes it as "completed", since retired work was built. Close does too, unless the item never reached Execute, in which case it was decided against and closes as "not planned". Moving it back out of either reopens it. **Maintain and Park leave the issue open**: maintained work is still live, and parked work is expected back. The script does this as part of `move`; never close or reopen an issue by hand.

## When the board and the record disagree

Show the user both and ask which is right. Do not push the record over the board on your own reading: the board may hold a change they made by hand.

## Boundaries

- Never pass `--charter` or `--type` with wording or a value the user has not seen and approved.
- Never change the board's gate, or close or reopen an issue, except through `move` or `board-push`.
- Never delete an issue or a comment.
- Never create an issue without the user's yes in this conversation.
