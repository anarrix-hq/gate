#!/usr/bin/env python3
# ROLE: one entry point for the gate hooks. Standard library only. No git:
# a gated project is any folder whose root holds an AGENDA.md.
#
#   SessionStart  -> tells the model the project's current gates, legacy gate
#                    names, missing PLAN.md / DECISIONS.md, and where the
#                    session-lock file lives.
#   PreToolUse    -> (Edit|Write|NotebookEdit) asks the user before a
#                    work file is changed while no item is at Execute or
#                    Maintain, or a plan file while none has reached Plan.
#   PostToolUse   -> (Edit|Write) after AGENDA.md changes, checks the gate
#                    names and reminds the model to keep the record in step.
#
# Contract (Claude Code hook protocol): the event arrives as JSON on standard
# input. This script always exits 0 and speaks through JSON on standard
# output. Anything unreadable fails open: a broken payload or a malformed
# agenda never blocks the user.
"""Gate hooks: session briefing, write guard, agenda check."""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

MAIN_GATES = ["Explore", "Discuss", "Capture", "Plan", "Execute", "Maintain"]
SIDE_GATES = ["Park", "Retire", "Close"]
ALL_GATES = MAIN_GATES + SIDE_GATES

# Other spellings of a current gate. Retire and Archive are one gate.
ALIASES = {
    "archive": "Retire",
    "archived": "Retire",
    "retired": "Retire",
    "parked": "Park",
    "closed": "Close",
}
# Names from the earlier gate set. Act became Execute. Done was removed and
# has no successor: each Done item needs the user's ruling.
LEGACY = {"act": "Execute", "done": None}

PLAN_OPEN = {"Plan", "Execute", "Maintain"}   # gates where plan files may change
WORK_OPEN = {"Execute", "Maintain"}           # gates where work files may change

# Root files that are record or governance, never product.
RECORD_NAMES = {"agenda.md", "decisions.md", "notes.md", "claude.md", "gate.md"}
RECORD_DIRS = {"notes", ".claude"}
PLAN_DIRS = {"specs", "plans"}


def normalize(raw):
    """Return (canonical gate or None, is_legacy) for a Gate cell."""
    key = re.sub(r"[*_`]", "", raw or "").strip().lower()
    for gate in ALL_GATES:
        if key == gate.lower():
            return gate, False
    if key in ALIASES:
        return ALIASES[key], False
    if key in LEGACY:
        return LEGACY[key], True
    return None, False


def split_row(line):
    """Cells of a markdown table row, or None when the line is not one."""
    text = line.strip()
    if not text.startswith("|"):
        return None
    cells = re.split(r"(?<!\\)\|", text)
    cells = cells[1:-1] if text.endswith("|") else cells[1:]
    return [cell.strip() for cell in cells]


def is_separator(cells):
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) for c in cells)


def parse_agenda(path):
    """Read the Item/Gate table of an AGENDA.md.

    Returns (rows, cols, table_end). Each row is a dict with item, raw,
    gate (canonical or None), legacy, last, next and line (0-based index).
    cols maps item/gate/last/next/priority/board to column numbers (all but
    item and gate may be None).
    table_end is the index of the table's final line, or None if no table.
    """
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    rows, cols, found_cols, table_end = [], None, None, None
    for index, line in enumerate(lines):
        cells = split_row(line)
        if cells is None:
            cols = None  # a table ends at the first non-table line
            continue
        low = [c.lower() for c in cells]
        if cols is None:
            if found_cols is None and "item" in low and "gate" in low:
                cols = {
                    "item": low.index("item"),
                    "gate": low.index("gate"),
                    "last": low.index("last change") if "last change" in low else None,
                    "next": low.index("next step") if "next step" in low else None,
                    "priority": low.index("priority") if "priority" in low else None,
                    "board": low.index("board") if "board" in low else None,
                }
                found_cols = cols
                table_end = index
            continue
        table_end = index
        if is_separator(cells) or len(cells) <= max(cols["item"], cols["gate"]):
            continue
        raw = cells[cols["gate"]]
        gate, legacy = normalize(raw)

        def cell(key):
            pos = cols[key]
            return cells[pos] if pos is not None and pos < len(cells) else ""

        rows.append({
            "item": cells[cols["item"]], "raw": raw, "gate": gate,
            "legacy": legacy, "last": cell("last"), "next": cell("next"),
            "priority": cell("priority"), "board": cell("board"),
            "line": index,
        })
    return rows, found_cols, table_end


def find_project(start):
    """Nearest folder at or above `start` that holds an AGENDA.md."""
    try:
        path = Path(start).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if not path.is_dir():
        path = path.parent
    for folder in [path, *path.parents]:
        if (folder / "AGENDA.md").is_file():
            return folder
    return None


def classify(project, file_path):
    """'record', 'plan' or 'work' for a file inside a gated project."""
    try:
        rel = Path(file_path).resolve().relative_to(project)
    except (OSError, ValueError):
        return "work"
    parts = [p.lower() for p in rel.parts]
    if not parts:
        return "work"
    if len(parts) == 1 and parts[0] in RECORD_NAMES:
        return "record"
    if len(parts) > 1 and parts[0] in RECORD_DIRS:
        return "record"
    if (len(parts) == 1 and parts[0] == "plan.md") or (len(parts) > 1 and parts[0] in PLAN_DIRS):
        return "plan"
    return "work"


def lock_path(session_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "unknown")
    return Path.home() / ".claude" / "state" / "gate" / (safe + ".json")


def read_lock(session_id):
    """The gate this session is locked to, or None."""
    try:
        data = json.loads(lock_path(session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    gate, _ = normalize(str(data.get("gate") or "")) if isinstance(data, dict) else (None, False)
    return gate


def gate_summary(rows):
    counts = Counter(r["gate"] or (r["raw"] + " (legacy)") for r in rows)
    return ", ".join("%s x%d" % (g, n) for g, n in counts.most_common()) or "no items"


def emit(event, **fields):
    out = {"hookEventName": event}
    out.update(fields)
    sys.stdout.write(json.dumps({"hookSpecificOutput": out}))


def short(text, limit=80):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def on_session_start(payload):
    project = find_project(payload.get("cwd") or ".")
    if project is None:
        return
    rows, _, _ = parse_agenda(project / "AGENDA.md")
    lines = ["Gate ledger for %s (AGENDA.md, %d items):" % (project.name, len(rows))]
    for row in rows:
        lines.append("- %s: %s" % (short(row["item"]), row["gate"] or row["raw"]))
    legacy = [r for r in rows if r["legacy"]]
    unknown = [r for r in rows if r["gate"] is None and not r["legacy"]]
    if legacy:
        lines.append(
            "Legacy gate names in AGENDA.md (%s). Act is now Execute, a plain "
            "rename. Done was removed: each Done item needs the user's "
            "ruling (Maintain, Retire or Close); do not pick for them."
            % ", ".join(sorted({r["raw"] for r in legacy}))
        )
    if unknown:
        lines.append("Unrecognized gate names: %s." % ", ".join(sorted({r["raw"] for r in unknown})))
    missing = [n for n in ("PLAN.md", "DECISIONS.md") if not (project / n).is_file()]
    if missing:
        lines.append("Missing at the project root: %s. The gate skill creates them." % ", ".join(missing))
    session = payload.get("session_id") or ""
    lock = read_lock(session)
    if lock:
        lines.append("This session is locked to the %s gate." % lock)
    lines.append("Session-lock file for this session: %s" % lock_path(session))
    config = os.environ.get("GATE_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "gate.json")
    if not os.path.isfile(config):
        lines.append("Gate setup is incomplete on this machine: there is no settings file. "
                     "Offer the gate skill's first-run setup before changing any gate.")
    else:
        try:
            with open(config, encoding="utf-8") as handle:
                board = (json.load(handle) or {}).get("board") or {}
            if board.get("owner") and board.get("project"):
                lines.append('Board in use: "%s" (#%s, %s).'
                             % (board.get("title") or "untitled", board["project"], board["owner"]))
        except (OSError, ValueError, AttributeError):
            pass
    lines.append("Gate bounds, transitions and the gate vault: use the gate skill.")
    emit("SessionStart", additionalContext="\n".join(lines))


def on_pre_tool(payload):
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(target, str) or not target:
        return
    path = Path(target).expanduser()
    if not path.is_absolute():
        path = Path(payload.get("cwd") or ".") / path
    project = find_project(path)
    if project is None:
        return
    kind = classify(project, path)
    if kind == "record":
        return
    rows, _, _ = parse_agenda(project / "AGENDA.md")
    lock = read_lock(payload.get("session_id") or "")
    gates = [lock] if lock else [r["gate"] for r in rows if r["gate"]]
    needed = PLAN_OPEN if kind == "plan" else WORK_OPEN
    if any(g in needed for g in gates):
        return
    if lock:
        where = "this session is locked to %s" % lock
        fix = "unlock the session or lock it to another gate"
    else:
        names = sorted(needed, key=ALL_GATES.index)
        where = "no item in %s is at %s (now: %s)" % (
            project.name, ", ".join(names[:-1]) + " or " + names[-1], gate_summary(rows))
        fix = "move an item to the right gate first"
    reason = (
        "Gate check: %s is a %s file and %s. Allow this only if you ordered "
        "it directly as ad-hoc work; otherwise %s."
        % (path.name, kind, where, fix)
    )
    emit("PreToolUse", permissionDecision="ask", permissionDecisionReason=reason)


def on_post_tool(payload):
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return
    target = tool_input.get("file_path")
    if not isinstance(target, str) or Path(target).name.lower() != "agenda.md":
        return
    path = Path(target).expanduser()
    if not path.is_absolute():
        path = Path(payload.get("cwd") or ".") / path
    if not path.is_file():
        return
    rows, cols, _ = parse_agenda(path)
    notes = []
    if cols is None:
        notes.append("AGENDA.md has no table with Item and Gate columns, so its gates cannot be read.")
    legacy = sorted({r["raw"] for r in rows if r["legacy"]})
    unknown = sorted({r["raw"] for r in rows if r["gate"] is None and not r["legacy"]})
    if legacy:
        notes.append("Legacy gate names remain: %s (Act is now Execute; Done needs the user's ruling)." % ", ".join(legacy))
    if unknown:
        notes.append("Unrecognized gate names: %s. Valid: %s." % (", ".join(unknown), ", ".join(ALL_GATES)))
    scripted = (Path(__file__).resolve().parent.parent / "scripts" / "gate.py").is_file()
    if scripted:
        notes.append(
            "AGENDA.md was edited directly. If a gate changed, the gate record "
            "missed it: run gate.py sync to see the drift, and use gate.py move "
            "for transitions."
        )
    else:
        notes.append(
            "AGENDA.md changed. If a gate changed, append the row to the "
            "project's Gate Record and refresh Gate Ledger and the project "
            "Index in the vault in this same turn."
        )
    emit("PostToolUse", additionalContext="Gate check: " + " ".join(notes))


HANDLERS = {
    "SessionStart": on_session_start,
    "PreToolUse": on_pre_tool,
    "PostToolUse": on_post_tool,
}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    try:
        payload = json.loads(sys.stdin.read())
    except ValueError as err:
        sys.stderr.write("gate_hook: could not parse payload: %s\n" % err)
        return 0
    if not isinstance(payload, dict):
        return 0
    handler = HANDLERS.get(payload.get("hook_event_name"))
    if handler is None:
        return 0
    try:
        handler(payload)
    except Exception as err:  # fail open: a hook bug must not block work
        sys.stderr.write("gate_hook: %s: %s\n" % (type(err).__name__, err))
    return 0


if __name__ == "__main__":
    sys.exit(main())
