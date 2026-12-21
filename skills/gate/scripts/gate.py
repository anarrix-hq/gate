#!/usr/bin/env python3
# ROLE: the gate skill's one writer. Moves items between gates, keeps the
# project's AGENDA.md and the Obsidian-compatible gate vault in step, and
# makes sure each project root has a PLAN.md and a DECISIONS.md.
# Standard library only. No git: a project is a folder with an AGENDA.md.
#
# It also keeps the GitHub Projects board in step for items linked to an
# issue (a Board cell such as tracker#9), when a board is configured.
#
# Exit codes: 0 done, 1 usage or data error, 3 skip warning (nothing was
# changed; re-run with --ack-skip after warning the user), 4 drift
# between AGENDA.md and the gate record or the board, 5 input needed from
# the user (a priority, an issue charter; nothing was changed), 6 the
# markdown record was written but the board update failed.
"""Gate transitions and the gate vault."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
import gate_hook as core  # noqa: E402  (shared parsing; the hook is self-contained)

TODAY = datetime.date.today().isoformat()

AGENDA_TEMPLATE = """# Agenda: gates

Each item sits at one gate. The gates, their bounds and the transition rules
are in the gate skill. Only the user moves an item; transitions are
announced in chat and written here in the same turn.

| Item | Gate | Last change | Next step |
|---|---|---|---|
"""

PLAN_TEMPLATE = """# Plan

The plan for this project, or the index to where its plans and specs live.
One section per agenda item that has reached Plan, with its steps as
checkboxes so progress can be read at a glance.

## Index

No plan documents yet.

## Items
"""

DECISIONS_TEMPLATE = """# Decisions ledger

The canonical register of this project's decisions. LOCKED = closed by the
user, never argue or reopen. SETTLED = in force, revisitable on new
evidence (acknowledge the entry when doing so). PENDING = awaiting the
user. Consult this file before questioning any decision.

## Locked

## Settled

## Pending
"""

RECORD_HEADER = """---
type: gate-record
project: "{name}"
root: "{root}"
---

# {name}: gate record

Append-only. One row per gate change, oldest first.

| Date | Item | From | To | Note |
|---|---|---|---|---|
"""


PRIORITIES = ["Now", "Soon", "Later"]
ISSUE_GATES = {"Discuss", "Capture", "Plan", "Execute", "Maintain"}  # an issue exists from Discuss on
CLOSING_GATES = {"Retire", "Close"}                                  # gates that close the issue

LOG_HEADER = """---
type: gate-log
project: "{name}"
---

# {name}: log

Append-only. Things that happened, oldest first. Decisions, plans and next
steps live in their own files; an entry here only points to them.

| Date | Item | Entry | Pointer |
|---|---|---|---|
"""


class GateError(Exception):
    pass


class IssueNotOnBoard(Exception):
    """The issue was created, but adding it to the board failed."""

    def __init__(self, ref, url, cause):
        super().__init__(str(cause))
        self.ref, self.url = ref, url


class BoardError(Exception):
    pass


# ---------- small helpers ----------

def load_config():
    """~/.claude/gate.json (or the file named by GATE_CONFIG), or {}."""
    path = os.environ.get("GATE_CONFIG")
    config = Path(path).expanduser() if path else Path.home() / ".claude" / "gate.json"
    if not config.is_file():
        return {}
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except ValueError:
        raise GateError("%s is not valid JSON." % config)
    return data if isinstance(data, dict) else {}


def vault_path():
    env = os.environ.get("GATE_VAULT")
    if env:
        return Path(env).expanduser()
    value = load_config().get("vault")
    if value:
        return Path(value).expanduser()
    return Path.home() / "Gates"


CONFIG_NOTE = "Configuration.md"
DEFAULT_TYPES = ["internal", "client", "shared"]
CONFIG_NOTE_TEXT = """---
type: gate-configuration
---

# Gate configuration

Yours to edit. The gate skill reads this file; it never overwrites it.

## Types

What kind of work an item is. One per line. The first is the default for a
new item; the others are used only when you say so. If you use a GitHub
board, keep its Type field's options the same as this list.

- internal
- client
- shared
"""


def item_types(vault=None):
    """The user's types from <vault>/Configuration.md; the first is the default."""
    note = (vault or vault_path()) / CONFIG_NOTE
    found = []
    if note.is_file():
        inside = False
        for line in note.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("#"):
                inside = line.lstrip("#").strip().lower() == "types"
                continue
            m = re.match(r"\s*[-*+]\s+(.+?)\s*$", line)
            if inside and m:
                found.append(m.group(1).strip("`"))
    return found or list(DEFAULT_TYPES)


def pick_type(value):
    types = item_types()
    if not value:
        return types[0]
    for t in types:
        if t.lower() == value.lower():
            return t
    raise GateError("'%s' is not one of the types in %s: %s. Add it there first if the user wants it."
                    % (value, CONFIG_NOTE, ", ".join(types)))


def ensure_config_note(vault):
    note = vault / CONFIG_NOTE
    if not note.is_file():
        write_text(note, CONFIG_NOTE_TEXT)
        return True
    return False


def config_file():
    path = os.environ.get("GATE_CONFIG")
    return Path(path).expanduser() if path else Path.home() / ".claude" / "gate.json"


def norm_priority(value):
    """None when not given, "" for an explicit none, else Now/Soon/Later."""
    if value is None:
        return None
    key = value.strip().lower()
    if key in ("none", "-", ""):
        return ""
    for name in PRIORITIES:
        if key == name.lower():
            return name
    raise GateError("'%s' is not a priority. Priorities: %s, or none." % (value, ", ".join(PRIORITIES)))


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "-", name).strip() or "project"


def esc(text):
    return " ".join(str(text).split()).replace("|", "\\|") if text else ""


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def posix(path):
    return str(path).replace("\\", "/")


def canonical(name):
    gate, legacy = core.normalize(name)
    if gate is None or legacy:
        raise GateError("'%s' is not a gate. Gates: %s (Archive = Retire)."
                        % (name, ", ".join(core.ALL_GATES)))
    return gate


def show(row):
    return row["gate"] or (row["raw"] + " (legacy)")


# ---------- vault: record, registry ----------

def project_dir(vault, name):
    return vault / "Projects" / safe_name(name)


def record_file(vault, name):
    return project_dir(vault, name) / "Gate Record.md"


def registry(vault):
    """{project name: root Path} read from each Gate Record's frontmatter."""
    found = {}
    base = vault / "Projects"
    if not base.is_dir():
        return found
    for folder in sorted(base.iterdir()):
        record = folder / "Gate Record.md"
        if not record.is_file():
            continue
        head = record.read_text(encoding="utf-8", errors="replace")[:2000]
        root = re.search(r'^root:\s*"?(.*?)"?\s*$', head, re.M)
        name = re.search(r'^project:\s*"?(.*?)"?\s*$', head, re.M)
        if root:
            found[name.group(1) if name else folder.name] = Path(root.group(1))
    return found


def registered_name(vault, root):
    for name, path in registry(vault).items():
        try:
            if path.resolve() == root.resolve():
                return name
        except OSError:
            continue
    return None


def read_record(vault, name):
    path = record_file(vault, name)
    entries = []
    if not path.is_file():
        return entries
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cells = core.split_row(line)
        if not cells or len(cells) < 4 or core.is_separator(cells) or cells[0].lower() == "date":
            continue
        cells += [""] * (5 - len(cells))
        entries.append(dict(zip(("date", "item", "from", "to", "note"), cells)))
    return entries


def append_record(vault, name, root, entries):
    path = record_file(vault, name)
    if path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        text = RECORD_HEADER.format(name=name, root=posix(root))
    if not text.endswith("\n"):
        text += "\n"
    for e in entries:
        text += "| %s | %s | %s | %s | %s |\n" % (
            e["date"], esc(e["item"]), e["from"], e["to"], esc(e.get("note", "")))
    write_text(path, text)


def history(entries, item):
    """Every gate the record shows this item has been at."""
    key = item.strip().lower()
    seen = set()
    for e in entries:
        if e["item"].replace("\\|", "|").strip().lower() == key:
            for field in ("from", "to"):
                gate, legacy = core.normalize(e[field].replace("(legacy)", ""))
                if gate:
                    seen.add(gate)
                if e[field].lower().startswith("done"):
                    seen.add("Done")
    return seen


# ---------- board: GitHub Projects, through the gh command ----------

def run_gh(*args):
    exe = shutil.which("gh")
    if exe is None:
        raise BoardError("the gh command is not installed or not on PATH")
    try:
        done = subprocess.run([exe, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise BoardError("gh %s: %s" % (args[0], err))
    if done.returncode != 0:
        raise BoardError("gh %s: %s" % (" ".join(args[:2]), (done.stderr or done.stdout).strip()[:400]))
    return done.stdout


def parse_ref(text, owner):
    """'tracker#9', 'website#1' or 'owner/repo#9' -> ('owner/repo', 9)."""
    m = re.fullmatch(r"(?:([\w.-]+)/)?([\w.-]+)#(\d+)", (text or "").strip())
    if not m:
        return None
    return "%s/%s" % (m.group(1) or owner, m.group(2)), int(m.group(3))


class Board:
    """One GitHub Projects board. Reads are cached for the life of the call."""

    def __init__(self, config):
        self.owner = str(config["owner"])
        self.number = str(config["project"])
        self.repo = config.get("repo")
        self.title = config.get("title")
        self._id = self._fields = self._items = None
        self._new = {}

    def label(self):
        """How the board is named in messages: by its saved title and number."""
        if self.title:
            return 'board "%s" (#%s)' % (self.title, self.number)
        return "board #%s of %s" % (self.number, self.owner)

    @property
    def project_id(self):
        if self._id is None:
            self._id = json.loads(run_gh("project", "view", self.number, "--owner", self.owner,
                                         "--format", "json"))["id"]
        return self._id

    def field(self, name):
        if self._fields is None:
            data = json.loads(run_gh("project", "field-list", self.number, "--owner", self.owner,
                                     "--format", "json"))
            self._fields = {f["name"]: f for f in data["fields"]}
        if name not in self._fields:
            raise BoardError("the board has no '%s' field" % name)
        return self._fields[name]

    def item(self, ref):
        if self._items is None:
            data = json.loads(run_gh("project", "item-list", self.number, "--owner", self.owner,
                                     "--format", "json", "--limit", "500"))
            self._items = data["items"]
        repo, number = ref
        if (repo.lower(), number) in self._new:
            return self._new[(repo.lower(), number)]
        for item in self._items:
            content = item.get("content") or {}
            if content.get("number") == number and str(content.get("repository", "")).lower() == repo.lower():
                return item
        raise BoardError("%s#%d is not on %s" % (repo, number, self.label()))

    def items(self):
        """Every item on the board."""
        if self._items is None:
            data = json.loads(run_gh("project", "item-list", self.number, "--owner", self.owner,
                                     "--format", "json", "--limit", "500"))
            self._items = data["items"]
        return self._items

    def set_select(self, ref, field_name, option_name):
        field = self.field(field_name)
        option = next((o for o in field.get("options") or [] if o["name"] == option_name), None)
        if option is None:
            raise BoardError("the board's %s field has no option '%s'" % (field_name, option_name))
        run_gh("project", "item-edit", "--project-id", self.project_id, "--id", self.item(ref)["id"],
               "--field-id", field["id"], "--single-select-option-id", option["id"])

    def set_text(self, ref, field_name, text):
        run_gh("project", "item-edit", "--project-id", self.project_id, "--id", self.item(ref)["id"],
               "--field-id", self.field(field_name)["id"], "--text", text)

    def comment(self, ref, body):
        run_gh("issue", "comment", str(ref[1]), "--repo", ref[0], "--body", body)

    def create(self, title, body, repo=None):
        """Create an issue and add it to the board. Returns (ref, url)."""
        repo = repo or self.repo
        if not repo:
            raise BoardError("no repository for new issues: set \"repo\" under \"board\" in gate.json")
        if "/" not in repo:
            repo = "%s/%s" % (self.owner, repo)
        out = run_gh("issue", "create", "--repo", repo, "--title", title, "--body", body)
        url = out.strip().splitlines()[-1].strip()
        m = re.search(r"/issues/(\d+)$", url)
        if not m:
            raise BoardError("could not read the new issue's address from: %s" % out.strip()[:200])
        number = int(m.group(1))
        try:
            added = json.loads(run_gh("project", "item-add", self.number, "--owner", self.owner,
                                      "--url", url, "--format", "json"))
        except (BoardError, ValueError, KeyError) as err:
            raise IssueNotOnBoard((repo, number), url, err)
        self._new[(repo.lower(), number)] = {"id": added["id"], "title": title, "gate": None, "priority": None}
        return (repo, number), url

    def set_open(self, ref, gate, executed=True):
        """Close the issue at Retire or Close, reopen it anywhere else. Returns what was done.

        Retire is work that was built and is being archived, so it closes as
        completed. Close does too, unless the item never reached Execute:
        then it was decided against, and closes as not planned.
        """
        state = json.loads(run_gh("issue", "view", str(ref[1]), "--repo", ref[0], "--json", "state"))["state"]
        if gate in CLOSING_GATES and state == "OPEN":
            reason = "completed" if (gate == "Retire" or executed) else "not planned"
            run_gh("issue", "close", str(ref[1]), "--repo", ref[0], "--reason", reason)
            return "issue closed as %s" % reason
        if gate not in CLOSING_GATES and state == "CLOSED":
            run_gh("issue", "reopen", str(ref[1]), "--repo", ref[0])
            return "issue reopened"
        return None

    def cell(self, ref):
        """How a reference is written in the Board column."""
        repo, number = ref
        owner, _, name = repo.partition("/")
        return "%s#%d" % (name if owner.lower() == self.owner.lower() else repo, number)


def list_boards(owner):
    """The owner's GitHub projects: a list of {number, title, closed}."""
    data = json.loads(run_gh("project", "list", "--owner", owner, "--format", "json", "--limit", "100"))
    return [{"number": p.get("number"), "title": p.get("title") or "", "closed": bool(p.get("closed"))}
            for p in data.get("projects") or []]


def board_title(owner, number):
    """The board's title as GitHub has it."""
    return json.loads(run_gh("project", "view", str(number), "--owner", owner, "--format", "json")).get("title")


def get_board():
    config = load_config().get("board")
    if not isinstance(config, dict) or not config.get("owner") or not config.get("project"):
        return None
    return Board(config)


def board_push(row, gate=None, old=None, priority=None, next_step=None, note=None, executed=True):
    """Mirror a change onto the board for a linked item. Returns a status line.

    Raises BoardError if the board could not be updated.
    """
    board = get_board()
    if board is None:
        return "No board configured; board unchanged."
    ref = parse_ref(row.get("board"), board.owner)
    if ref is None:
        return "Not linked to a board issue (no Board cell); board unchanged."
    done = []
    if gate:
        board.set_select(ref, "Gate", gate)
        body = "Gate: %s -> %s, at the user's instruction." % (old, gate)
        if note:
            body += " " + note
        board.comment(ref, body)
        done.append("Gate %s, logged as a comment" % gate)
        changed = board.set_open(ref, gate, executed)
        if changed:
            done.append(changed)
    if priority:
        board.set_select(ref, "Priority", priority)
        done.append("Priority %s" % priority)
    if next_step:
        board.set_text(ref, "Next Action", next_step)
        done.append("Next Action")
    return "Board %s#%d updated: %s." % (ref[0], ref[1], "; ".join(done) or "nothing to change")


def finish_board(row, **changes):
    """Run board_push, print the outcome, return the exit code (0 or 6)."""
    try:
        print(board_push(row, **changes))
        return 0
    except BoardError as err:
        print("BOARD UPDATE FAILED: %s" % err)
        print("The markdown record is written and correct; the board was not fully updated. "
              "Tell the user, then retry with: gate.py board-push \"%s\"" % row["item"])
        return 6


# ---------- project: agenda, root files ----------

def resolve_project(arg):
    project = core.find_project(arg or os.getcwd())
    if project is None:
        raise GateError("No AGENDA.md at or above %s. Register the project first: gate.py init"
                        % (arg or os.getcwd()))
    return project


def load(root):
    rows, cols, table_end = core.parse_agenda(root / "AGENDA.md")
    if cols is None:
        raise GateError("%s has no table with Item and Gate columns." % (root / "AGENDA.md"))
    return rows, cols, table_end


def match_item(rows, wanted):
    key = wanted.strip().lower()
    exact = [r for r in rows if r["item"].strip().lower() == key]
    if len(exact) == 1:
        return exact[0]
    partial = [r for r in rows if key in r["item"].lower()]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise GateError("No agenda item matches '%s'. Items: %s"
                        % (wanted, "; ".join(r["item"] for r in rows) or "(none)"))
    raise GateError("'%s' matches several items; name one exactly: %s"
                    % (wanted, "; ".join(r["item"] for r in partial)))


def edit_agenda(root, edit):
    """Apply edit(lines) to AGENDA.md, keeping its line endings."""
    path = root / "AGENDA.md"
    with open(path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    newline = "\r\n" if "\r\n" in text else "\n"
    trailing = text.endswith(("\n", "\r"))
    lines = text.splitlines()
    edit(lines)
    write_text(path, newline.join(lines) + (newline if trailing else ""))


def ensure_column(root, key, title):
    """Add the optional Priority or Board column to the agenda table if absent."""
    _, cols, table_end = load(root)
    if cols[key] is not None:
        return
    position = cols["gate"] + 1 if key == "priority" else None  # None: append

    def edit(lines):
        start = None
        for index in range(table_end + 1):
            cells = core.split_row(lines[index])
            if cells is None:
                continue
            low = [c.lower() for c in cells]
            if start is None:
                if "item" not in low or "gate" not in low:
                    continue
                start, value = index, title
            else:
                value = "---" if core.is_separator(cells) else ""
            cells.insert(len(cells) if position is None else min(position, len(cells)), value)
            lines[index] = "| " + " | ".join(cells) + " |"
    edit_agenda(root, edit)


def set_cells(root, row, cols, gate=None, date=None, next_step=None, priority=None, board=None):
    def edit(lines):
        cells = core.split_row(lines[row["line"]])
        width = max(c for c in cols.values() if c is not None) + 1
        cells += [""] * (width - len(cells))
        if gate is not None:
            cells[cols["gate"]] = gate
        if date is not None and cols["last"] is not None:
            cells[cols["last"]] = date
        if next_step is not None and cols["next"] is not None:
            cells[cols["next"]] = esc(next_step)
        if priority is not None and cols["priority"] is not None:
            cells[cols["priority"]] = priority
        if board is not None and cols["board"] is not None:
            cells[cols["board"]] = board
        lines[row["line"]] = "| " + " | ".join(cells) + " |"
    edit_agenda(root, edit)


def ensure_root_files(root):
    created = []
    for name, template in (("PLAN.md", PLAN_TEMPLATE), ("DECISIONS.md", DECISIONS_TEMPLATE)):
        if not (root / name).is_file():
            write_text(root / name, template)
            created.append(name)
    return created


def unchecked_steps(root):
    plan = root / "PLAN.md"
    if not plan.is_file():
        return 0
    return len(re.findall(r"^\s*[-*] \[ \]", plan.read_text(encoding="utf-8", errors="replace"), re.M))


# ---------- vault: generated notes ----------

def plan_outline(root):
    plan = root / "PLAN.md"
    if not plan.is_file():
        return ["- PLAN.md is missing."]
    out = []
    for line in plan.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^(#{2,3})\s+(.*\S)", line)
        if m:
            out.append("%s- %s" % ("  " if len(m.group(1)) == 3 else "", m.group(2)))
    return out[:80] or ["- No sections yet."]


def decisions_outline(root):
    ledger = root / "DECISIONS.md"
    if not ledger.is_file():
        return ["DECISIONS.md is missing."]
    tiers, tier = {}, None
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^##\s+(.*\S)", line)
        if m:
            tier = m.group(1)
            tiers.setdefault(tier, [])
            continue
        m = re.match(r"^###\s+(.*\S)", line)
        if m and tier:
            tiers[tier].append(m.group(1))
    out = []
    for name, titles in tiers.items():
        out.append("### %s (%d)" % (name, len(titles)))
        out.extend("- %s" % t for t in titles)
        if not titles:
            out.append("- None.")
        out.append("")
    return out or ["No sections found."]


def board_cell(row):
    """The Board cell as a link to its issue, where it can be read as one."""
    config = load_config().get("board")
    owner = config.get("owner") if isinstance(config, dict) else None
    ref = parse_ref(row.get("board"), owner or "") if row.get("board") else None
    if ref is None or "/" not in ref[0].strip("/") or ref[0].startswith("/"):
        return row.get("board") or ""
    return "[%s](https://github.com/%s/issues/%d)" % (row["board"], ref[0], ref[1])


def file_link(label, path):
    try:
        return "[%s](%s)" % (label, path.resolve().as_uri())
    except (OSError, ValueError):
        return "%s (`%s`)" % (label, posix(path))


def write_index(vault, name, root):
    folder = safe_name(name)
    lines = [
        "---", "type: project-index", 'project: "%s"' % name,
        'root: "%s"' % posix(root), "updated: %s" % TODAY, "---", "",
        "# %s: index" % name, "",
        "Generated by the gate skill; edits here are overwritten.", "",
        "- Gate record: [[Projects/%s/Gate Record|gate record]]" % folder,
        "- Plan: %s" % file_link("PLAN.md", root / "PLAN.md"),
        "- Decision ledger: %s" % file_link("DECISIONS.md", root / "DECISIONS.md"),
        "- Log: [[Projects/%s/Log|log]]" % folder,
        "- All projects: [[Gate Ledger]]", "",
        "## Current gates", "",
    ]
    if (root / "AGENDA.md").is_file():
        rows, _, _ = core.parse_agenda(root / "AGENDA.md")
        lines += ["| Item | Gate | Priority | Last change | Board |", "|---|---|---|---|---|"]
        lines += ["| %s | %s | %s | %s | %s |" % (r["item"], show(r), r["priority"], r["last"], board_cell(r))
                  for r in rows]
    else:
        lines.append("Project folder or AGENDA.md not found at the recorded root.")
    lines += ["", "## Plan outline", ""] + plan_outline(root)
    lines += ["", "## Decisions", ""] + decisions_outline(root)
    write_text(project_dir(vault, name) / "Index.md", "\n".join(lines).rstrip() + "\n")


def write_ledger(vault):
    lines = [
        "---", "type: gate-ledger", "updated: %s" % TODAY, "---", "",
        "# Gate ledger", "",
        "The current gate of every item in every registered project. "
        "Generated by the gate skill from each project's AGENDA.md; edits here are overwritten.", "",
    ]
    projects = registry(vault)
    if not projects:
        lines.append("No projects registered yet.")
    for name, root in projects.items():
        folder = safe_name(name)
        lines += ["## %s" % name, "",
                  "[[Projects/%s/Index|index]] · [[Projects/%s/Gate Record|gate record]]" % (folder, folder), ""]
        if not (root / "AGENDA.md").is_file():
            lines += ["Project folder or AGENDA.md not found at `%s`." % posix(root), ""]
            continue
        rows, _, _ = core.parse_agenda(root / "AGENDA.md")
        lines += ["| Item | Gate | Priority | Since | Board | Next step |", "|---|---|---|---|---|---|"]
        lines += ["| %s | %s | %s | %s | %s | %s |"
                  % (r["item"], show(r), r["priority"], r["last"], board_cell(r), r["next"]) for r in rows]
        lines.append("")
    write_text(vault / "Gate Ledger.md", "\n".join(lines).rstrip() + "\n")


def drift(vault, name, root):
    """Items whose AGENDA.md gate differs from the last recorded gate."""
    rows, _, _ = load(root)
    last = {}
    for e in read_record(vault, name):
        last[e["item"].replace("\\|", "|").strip().lower()] = e["to"]
    out = []
    for r in rows:
        recorded = last.get(r["item"].strip().lower())
        if recorded is None or core.normalize(recorded.replace("(legacy)", ""))[0] != r["gate"] \
                or (r["gate"] is None and not recorded.lower().startswith(r["raw"].lower())):
            out.append((r, recorded))
    return out


def refresh(vault, name, root):
    write_index(vault, name, root)
    write_ledger(vault)


# ---------- commands ----------

def cmd_init(args):
    if not os.environ.get("GATE_VAULT") and not load_config().get("vault"):
        raise GateError("No vault folder has been chosen yet. Run first: gate.py setup --vault \"<folder>\"")
    vault = vault_path()
    root = Path(args.project or os.getcwd()).expanduser().resolve()
    if not root.is_dir():
        raise GateError("%s is not a folder." % root)
    name = args.name or registered_name(vault, root) or root.name
    known = registry(vault).get(name)
    if known is not None and known.resolve() != root:
        raise GateError("'%s' is already registered at %s. Pass --name to register this folder under another name."
                        % (name, posix(known)))
    if not (root / "AGENDA.md").is_file():
        write_text(root / "AGENDA.md", AGENDA_TEMPLATE)
        print("Created AGENDA.md")
    for created in ensure_root_files(root):
        print("Created %s" % created)
    rows, _, _ = load(root)
    if not record_file(vault, name).is_file():
        append_record(vault, name, root, [{
            "date": r["last"] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["last"]) else TODAY,
            "item": r["item"], "from": "-", "to": show(r),
            "note": "baseline at registration",
        } for r in rows])
        print("Registered %s in the vault with %d baseline rows." % (name, len(rows)))
    else:
        print("%s was already registered." % name)
    refresh(vault, name, root)
    print("Vault: %s" % posix(vault))
    report_legacy(rows)
    return 0


def report_legacy(rows):
    act = [r["item"] for r in rows if r["legacy"] and r["gate"] == "Execute"]
    done = [r["item"] for r in rows if r["legacy"] and r["gate"] is None]
    if act:
        print("Legacy 'Act' on %d item(s): gate.py migrate renames it to Execute." % len(act))
    if done:
        print("Legacy 'Done' on %d item(s). Done was removed; each needs the user's "
              "ruling (Maintain, Retire or Close):" % len(done))
        for item in done:
            print("  - %s" % item)


def context(args):
    vault = vault_path()
    root = resolve_project(args.project)
    name = registered_name(vault, root)
    if name is None:
        raise GateError("%s is not registered in the vault. Run: gate.py init --project \"%s\""
                        % (root.name, posix(root)))
    return vault, root, name


def cmd_add(args):
    vault, root, name = context(args)
    rows, cols, table_end = load(root)
    gate = canonical(args.gate)
    priority = norm_priority(args.priority)
    if any(r["item"].strip().lower() == args.item.strip().lower() for r in rows):
        raise GateError("An item named '%s' already exists." % args.item)
    issue = wants_issue(args, gate, False)
    issue_type = pick_type(args.type) if issue else None   # an unknown type stops here, before any write
    if needed_inputs(args.item, gate, False, priority, issue, args.charter, issue_repo_known(args)):
        return 5
    if priority:
        ensure_column(root, "priority", "Priority")
        rows, cols, table_end = load(root)
    width = max(c for c in cols.values() if c is not None) + 1
    cells = [""] * width
    cells[cols["item"]] = esc(args.item)
    cells[cols["gate"]] = gate
    if priority:
        cells[cols["priority"]] = priority
    if cols["last"] is not None:
        cells[cols["last"]] = TODAY
    if cols["next"] is not None:
        cells[cols["next"]] = esc(args.next or "")
    edit_agenda(root, lambda lines: lines.insert(table_end + 1, "| " + " | ".join(cells) + " |"))
    append_record(vault, name, root, [{"date": TODAY, "item": args.item, "from": "-", "to": gate,
                                       "note": args.note or "opened"}])
    for created in ensure_root_files(root):
        print("Created %s" % created)
    refresh(vault, name, root)
    print("Opened '%s' at %s in %s." % (args.item, gate, name))
    if issue:
        return create_issue(root, vault, name, args.item, gate, args.charter, issue_type,
                            priority or None, args.next, args.repo)
    if gate not in ISSUE_GATES:
        print("No board issue yet: one is created when the item reaches Discuss.")
    return 0


def skip_warnings(root, row, to, seen):
    planned = bool(seen & {"Plan", "Execute", "Maintain", "Done"})
    executed = bool(seen & {"Execute", "Maintain", "Done"})
    warnings = []
    if to in ("Execute", "Maintain") and not planned:
        warnings.append("Skips Plan: '%s' has never been at Plan, so there is no agreed plan "
                        "for the work to stay within." % row["item"])
    if to == "Maintain":
        if not executed:
            warnings.append("Skips Execute: '%s' has never been at Execute, so there is no "
                            "finished build to maintain." % row["item"])
        elif row["gate"] == "Execute":
            open_steps = unchecked_steps(root)
            if open_steps:
                warnings.append("Execute may be unfinished: PLAN.md still has %d unchecked "
                                "step(s) (counted across the whole project)." % open_steps)
    return warnings


def wants_issue(args, gate, linked):
    """True when this arrival should create the item's board issue."""
    return (gate in ISSUE_GATES and not linked and not getattr(args, "no_issue", False)
            and get_board() is not None)


def issue_repo_known(args):
    """True when a new issue has a repository to go in: --repo, or the one in the settings."""
    board = get_board()
    return bool(getattr(args, "repo", None) or (board is not None and board.repo))


def needed_inputs(item, gate, has_priority, priority, issue, charter, repo_known=True):
    """Print what must be asked of the user first. Returns 5 if anything is missing, else 0."""
    needs = []
    if gate == "Discuss" and not has_priority and priority is None:
        needs.append("PRIORITY: ask the user: Now, Soon or Later? Pass --priority <value> "
                     "(or --priority none if they decline to set one).")
    if issue and not charter:
        needs.append("CHARTER: this item gets its board issue now. Draft a one-paragraph charter, "
                     "show it to the user, and pass the approved text as --charter \"...\" "
                     "(or --no-issue if they want no issue for this item).")
    if issue and not repo_known:
        needs.append("REPOSITORY: no repository is set for new issues. Ask the user which to use, "
                     "then set it with: gate.py setup --repo <name> (or pass --repo <name> here).")
    if not needs:
        return 0
    print("INPUT NEEDED before '%s' can enter %s. Nothing was changed." % (item, gate))
    for need in needs:
        print("  - %s" % need)
    return 5


def create_issue(root, vault, name, item_name, gate, charter, issue_type, priority, next_step, repo):
    """Create the board issue for an item, link it in AGENDA.md, set its fields. Returns 0 or 6."""
    board = get_board()
    try:
        ref, url = board.create(item_name, charter, repo)
    except IssueNotOnBoard as err:
        print("BOARD UPDATE FAILED: the issue was created, but it could not be added to %s: %s"
              % (board.label(), err))
        print("The issue is at %s. Do not create another." % err.url)
        print("The markdown record is written and correct. Tell the user. Once the issue has been added "
              "to the board on GitHub, link it with: gate.py board-link \"%s\" %s"
              % (item_name, board.cell(err.ref)))
        return 6
    except BoardError as err:
        print("BOARD UPDATE FAILED: no issue was created: %s" % err)
        print("The markdown record is written and correct. Tell the user, then retry with: "
              "gate.py board-create \"%s\" --charter \"...\"" % item_name)
        return 6
    ensure_column(root, "board", "Board")
    rows, cols, _ = load(root)
    row = match_item(rows, item_name)
    set_cells(root, row, cols, board=board.cell(ref))
    refresh(vault, name, root)
    print("Created %s and added it to the board; linked as %s." % (url, board.cell(ref)))
    try:
        board.set_select(ref, "Gate", gate)
        board.set_select(ref, "Type", issue_type)
        if priority:
            board.set_select(ref, "Priority", priority)
        if next_step:
            board.set_text(ref, "Next Action", next_step)
        board.comment(ref, "Created at gate %s, at the user's instruction." % gate)
    except BoardError as err:
        print("BOARD UPDATE FAILED after the issue was created: %s" % err)
        print("Retry with: gate.py board-push \"%s\"" % item_name)
        return 6
    print("Board fields set: Gate %s, Type %s%s." % (gate, issue_type,
                                                    ", Priority %s" % priority if priority else ""))
    return 0


def cmd_move(args):
    vault, root, name = context(args)
    rows, cols, _ = load(root)
    row = match_item(rows, args.item)
    to = canonical(args.gate)
    priority = norm_priority(args.priority)
    if row["gate"] == to and not row["legacy"]:
        print("'%s' is already at %s. Nothing changed." % (row["item"], to))
        return 0
    seen = history(read_record(vault, name), row["item"])
    if row["gate"]:
        seen.add(row["gate"])
    if row["raw"].strip().lower() == "done":
        seen.add("Done")
    warnings = skip_warnings(root, row, to, seen)
    if warnings and not args.ack_skip:
        print("WARNING: moving '%s' from %s to %s:" % (row["item"], show(row), to))
        for w in warnings:
            print("  - %s" % w)
        print("Nothing was changed. Put these warnings to the user in chat, then "
              "carry out the transition by re-running with --ack-skip.")
        return 3
    issue = wants_issue(args, to, bool(row["board"].strip()))
    issue_type = pick_type(args.type) if issue else None   # an unknown type stops here, before any write
    if needed_inputs(row["item"], to, bool(row["priority"]), priority, issue, args.charter,
                     issue_repo_known(args)):
        return 5
    note = args.note or ""
    if warnings:
        skipped = "; ".join(w.split(":")[0] for w in warnings)
        note = (note + "; " if note else "") + "warned: " + skipped
    old = show(row)
    if priority:
        ensure_column(root, "priority", "Priority")
        rows, cols, _ = load(root)
        row = match_item(rows, row["item"])
    set_cells(root, row, cols, gate=to, date=TODAY, next_step=args.next, priority=priority or None)
    append_record(vault, name, root, [{"date": TODAY, "item": row["item"], "from": old,
                                       "to": to, "note": note}])
    for created in ensure_root_files(root):
        print("Created %s" % created)
    refresh(vault, name, root)
    print("Moved '%s': %s -> %s (%s). AGENDA.md, the gate record, the gate ledger and the "
          "project index are updated." % (row["item"], old, to, name))
    executed = bool(seen & {"Execute", "Maintain", "Done"})
    if to == "Retire" and not executed:
        print("NOTE: '%s' never reached Execute. Retire is for work that was built and is being "
              "archived; Close is the gate for work that was not acted on. The move was carried "
              "out as instructed; mention this to the user." % row["item"])
    if issue:
        return create_issue(root, vault, name, row["item"], to, args.charter, issue_type,
                            priority or row["priority"] or None, args.next or row["next"] or None,
                            args.repo)
    return finish_board(row, gate=to, old=old, priority=priority or None,
                        next_step=args.next, note=note, executed=executed)


def cmd_board_create(args):
    vault, root, name = context(args)
    rows, _, _ = load(root)
    row = match_item(rows, args.item)
    if get_board() is None:
        raise GateError("No board is configured in ~/.claude/gate.json.")
    if row["board"].strip():
        raise GateError("'%s' is already linked to %s." % (row["item"], row["board"]))
    if row["gate"] not in ISSUE_GATES | CLOSING_GATES | {"Park"}:
        raise GateError("'%s' is at %s. An issue is created only once an item has reached Discuss."
                        % (row["item"], show(row)))
    if not issue_repo_known(args):
        print("INPUT NEEDED: no repository is set for new issues. Nothing was changed. Ask the user "
              "which to use, then: gate.py setup --repo <name> (or pass --repo <name> here).")
        return 5
    return create_issue(root, vault, name, row["item"], row["gate"], args.charter, pick_type(args.type),
                        row["priority"] or None, row["next"] or None, args.repo)


def cmd_log(args):
    vault, root, name = context(args)
    rows, _, _ = load(root)
    row = match_item(rows, args.item)
    path = project_dir(vault, name) / "Log.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else LOG_HEADER.format(name=name)
    if not text.endswith("\n"):
        text += "\n"
    text += "| %s | %s | %s | %s |\n" % (args.date or TODAY, esc(row["item"]), esc(args.text),
                                         esc(args.pointer or ""))
    write_text(path, text)
    refresh(vault, name, root)
    print("Logged for '%s' in the vault: %s" % (row["item"], posix(path)))
    board = get_board()
    ref = parse_ref(row["board"], board.owner) if board else None
    if ref is None:
        print("Not linked to a board issue; the entry is in the vault only.")
        return 0
    try:
        board.comment(ref, args.text + (" See: %s" % args.pointer if args.pointer else ""))
    except BoardError as err:
        print("BOARD UPDATE FAILED: the entry is in the vault but was not posted to %s: %s"
              % (row["board"], err))
        return 6
    print("Posted as a comment on %s." % row["board"])
    return 0


def cmd_next(args):
    vault, root, name = context(args)
    rows, cols, _ = load(root)
    row = match_item(rows, args.item)
    if cols["next"] is None:
        raise GateError("AGENDA.md has no 'Next step' column.")
    if bool(args.text) == bool(args.waiting):
        raise GateError("Give either the next step text, or --waiting \"<who or what>\", not both.")
    text = args.text or "WAITING(%s): %s" % (TODAY, args.waiting)
    set_cells(root, row, cols, next_step=text)
    refresh(vault, name, root)
    print("Next step of '%s' is now: %s" % (row["item"], text))
    return finish_board(row, next_step=text)


def cmd_priority(args):
    vault, root, name = context(args)
    rows, cols, _ = load(root)
    row = match_item(rows, args.item)
    priority = norm_priority(args.value)
    ensure_column(root, "priority", "Priority")
    rows, cols, _ = load(root)
    row = match_item(rows, row["item"])
    set_cells(root, row, cols, priority=priority)
    refresh(vault, name, root)
    print("Priority of '%s' is now %s." % (row["item"], priority or "unset"))
    if not priority:
        if row["board"]:
            print("The board's Priority field is not cleared from here; clear it on the board if wanted.")
        return 0
    return finish_board(row, priority=priority)


def linked_board(row):
    board = get_board()
    if board is None:
        raise GateError("No board is configured. Add \"board\": {\"owner\": ..., \"project\": ...} "
                        "to ~/.claude/gate.json.")
    ref = parse_ref(row["board"], board.owner)
    if ref is None:
        raise GateError("'%s' has no Board cell. Link it first: gate.py board-link \"%s\" <repo>#<number>"
                        % (row["item"], row["item"]))
    return board, ref


def cmd_board_link(args):
    vault, root, name = context(args)
    rows, cols, _ = load(root)
    row = match_item(rows, args.item)
    board = get_board()
    if board is None:
        raise GateError("No board is configured in ~/.claude/gate.json.")
    ref = parse_ref(args.ref, board.owner)
    if ref is None:
        raise GateError("'%s' is not an issue reference. Use <repo>#<number>, such as tracker#9." % args.ref)
    try:
        item = board.item(ref)
    except BoardError as err:
        raise GateError(str(err))
    ensure_column(root, "board", "Board")
    rows, cols, _ = load(root)
    row = match_item(rows, row["item"])
    set_cells(root, row, cols, board=args.ref.strip())
    refresh(vault, name, root)
    print("Linked '%s' to %s#%d (\"%s\")." % (row["item"], ref[0], ref[1], item.get("title")))
    if item.get("gate") != show(row):
        print("The board says %s; the record says %s. Check with the user which is right; "
              "gate.py board-push sets the board to the record." % (item.get("gate"), show(row)))
        return 4
    return 0


def cmd_board_check(args):
    vault = vault_path()
    if args.all:
        targets = list(registry(vault).items())
    else:
        _, root, name = context(args)
        targets = [(name, root)]
    board = get_board()
    if board is None:
        raise GateError("No board is configured in ~/.claude/gate.json.")
    code = 0
    try:
        for name, root in targets:
            if not (root / "AGENDA.md").is_file():
                continue
            rows, _, _ = core.parse_agenda(root / "AGENDA.md")
            linked = [r for r in rows if parse_ref(r["board"], board.owner)]
            print("%s: %d of %d item(s) linked to the board." % (name, len(linked), len(rows)))
            for r in linked:
                item = board.item(parse_ref(r["board"], board.owner))
                problems = []
                if item.get("gate") != show(r):
                    problems.append("gate: board %s, record %s" % (item.get("gate"), show(r)))
                if r["priority"] and item.get("priority") != r["priority"]:
                    problems.append("priority: board %s, record %s" % (item.get("priority"), r["priority"]))
                print("  %s %s: %s" % ("DIFFERS" if problems else "ok", r["board"],
                                       "; ".join(problems) or show(r)))
                if problems:
                    code = 4
    except BoardError as err:
        raise GateError("could not read the board: %s" % err)
    return code


def cmd_board_push(args):
    vault, root, name = context(args)
    rows, _, _ = load(root)
    row = match_item(rows, args.item)
    seen = history(read_record(vault, name), row["item"])
    executed = bool(seen & {"Execute", "Maintain", "Done"})
    if row["gate"] is None:
        raise GateError("'%s' is at legacy gate %s, which the board cannot hold." % (row["item"], row["raw"]))
    board, ref = linked_board(row)
    try:
        before = board.item(ref).get("gate")
        if before != row["gate"]:
            board.set_select(ref, "Gate", row["gate"])
            board.comment(ref, "Gate field brought in line with the record: %s -> %s." % (before, row["gate"]))
        if row["priority"]:
            board.set_select(ref, "Priority", row["priority"])
        if row["next"]:
            board.set_text(ref, "Next Action", row["next"].replace("\\|", "|"))
        board.set_open(ref, row["gate"], executed)
    except BoardError as err:
        print("BOARD UPDATE FAILED: %s" % err)
        return 6
    print("Board %s#%d now matches the record: Gate %s (was %s)%s."
          % (ref[0], ref[1], row["gate"], before,
             ", Priority %s" % row["priority"] if row["priority"] else ""))
    return 0


def cmd_migrate(args):
    vault, root, name = context(args)
    rows, cols, _ = load(root)
    renamed = [r for r in rows if r["legacy"] and r["gate"] == "Execute"]
    for r in renamed:
        set_cells(root, r, cols, gate="Execute")
    if renamed:
        append_record(vault, name, root, [{"date": TODAY, "item": r["item"], "from": "Act (legacy)",
                                           "to": "Execute", "note": "rename only: Act is now Execute"}
                                          for r in renamed])
        print("Renamed Act to Execute on %d item(s)." % len(renamed))
    else:
        print("No Act items to rename.")
    rows, _, _ = load(root)
    report_legacy(rows)
    refresh(vault, name, root)
    return 0


def cmd_sync(args):
    vault = vault_path()
    if args.all:
        targets = list(registry(vault).items())
    else:
        _, root, name = context(args)
        targets = [(name, root)]
    code = 0
    for name, root in targets:
        if not (root / "AGENDA.md").is_file():
            print("%s: project folder or AGENDA.md not found at %s" % (name, posix(root)))
            continue
        for created in ensure_root_files(root):
            print("%s: created %s" % (name, created))
        gaps = drift(vault, name, root)
        if gaps and args.adopt:
            append_record(vault, name, root, [{
                "date": TODAY, "item": r["item"], "from": recorded or "-", "to": show(r),
                "note": "recorded from AGENDA.md (changed outside gate.py)"} for r, recorded in gaps])
            print("%s: recorded %d change(s) from AGENDA.md." % (name, len(gaps)))
        elif gaps:
            code = 4
            print("%s: AGENDA.md and the gate record disagree:" % name)
            for r, recorded in gaps:
                print("  - %s: AGENDA.md says %s, record says %s"
                      % (r["item"], show(r), recorded or "nothing"))
            print("  Check with the user which is right. To record AGENDA.md as it "
                  "stands, re-run with --adopt.")
        write_index(vault, name, root)
        print("%s: index refreshed." % name)
    write_ledger(vault)
    print("Gate ledger refreshed: %s" % posix(vault / "Gate Ledger.md"))
    return code


def cmd_status(args):
    vault = vault_path()
    if args.all:
        targets = list(registry(vault).items())
    else:
        root = resolve_project(args.project)
        targets = [(registered_name(vault, root) or root.name + " (not registered)", root)]
    for name, root in targets:
        print("%s  [%s]" % (name, posix(root)))
        if not (root / "AGENDA.md").is_file():
            print("  project folder or AGENDA.md not found")
            continue
        rows, _, _ = core.parse_agenda(root / "AGENDA.md")
        for r in rows:
            print("  %-9s %s  (since %s)" % (show(r), r["item"], r["last"] or "?"))
        missing = [n for n in ("PLAN.md", "DECISIONS.md") if not (root / n).is_file()]
        if missing:
            print("  missing at root: %s" % ", ".join(missing))
    print("Vault: %s" % posix(vault))
    return 0


DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
QUIET_GATES = {"Park", "Retire", "Close"}  # nothing is expected to happen at these


def days_since(date_text):
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(date_text)).days
    except ValueError:
        return None


def last_activity(vault, name, row):
    """Latest date on which the agenda, the gate record or the log shows this item moving."""
    key = row["item"].replace("\\|", "|").strip().lower()
    dates = [row["last"]] if DATE.fullmatch(row["last"] or "") else []
    for entry in read_record(vault, name):
        if entry["item"].replace("\\|", "|").strip().lower() == key and DATE.fullmatch(entry["date"]):
            dates.append(entry["date"])
    log = project_dir(vault, name) / "Log.md"
    if log.is_file():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            cells = core.split_row(line)
            if cells and len(cells) >= 2 and DATE.fullmatch(cells[0]) \
                    and cells[1].replace("\\|", "|").strip().lower() == key:
                dates.append(cells[0])
    return max(dates) if dates else None


def cmd_review(args):
    """Read-only summary of every registered project and the board. Changes nothing."""
    vault = vault_path()
    projects = registry(vault)
    entries, missing = [], []
    for name, root in projects.items():
        if not (root / "AGENDA.md").is_file():
            missing.append("%s (`%s`)" % (name, posix(root)))
            continue
        rows, _, _ = core.parse_agenda(root / "AGENDA.md")
        entries += [(name, r) for r in rows]

    board = get_board()
    board_items, board_note = None, "no board configured"
    if board is not None:
        try:
            board_items = board.items()
            board_note = "%s, %d item(s) read" % (board.label(), len(board_items))
        except BoardError as err:
            board_note = "%s NOT READ (%s); this review is from the markdown only" % (board.label(), err)

    def tag(name, r):
        return "%s (%s)" % (r["item"], name)

    out = ["# Project review, %s" % TODAY, "",
           "%d item(s) across %d project(s). Board: %s." % (len(entries), len(projects), board_note), ""]
    if missing:
        out += ["Project folder or AGENDA.md not found for: %s." % "; ".join(missing), ""]

    out += ["## Items by gate", ""]
    known = core.ALL_GATES
    for gate in known + ["(legacy or unrecognized)"]:
        group = [(n, r) for n, r in entries if (r["gate"] or "(legacy or unrecognized)") == gate]
        if not group:
            continue
        out += ["### %s (%d)" % (gate, len(group)), "",
                "| Item | Project | Priority | Next step | Board |", "|---|---|---|---|---|"]
        for n, r in group:
            label = r["item"] if r["gate"] else "%s [%s]" % (r["item"], r["raw"])
            out.append("| %s | %s | %s | %s | %s |" % (label, n, r["priority"], r["next"], r["board"]))
        out.append("")
    if not entries:
        out += ["No items. Register a project with: gate.py init", ""]

    attention = []

    def section(title, lines):
        if lines:
            attention.extend(["### %s (%d)" % (title, len(lines)), ""] + ["- %s" % l for l in lines] + [""])

    waiting = []
    for n, r in entries:
        m = re.match(r"WAITING\((\d{4}-\d{2}-\d{2})\):\s*(.*)", r["next"])
        if m:
            days = days_since(m.group(1))
            waiting.append("%s: waiting on %s, %s" % (tag(n, r), m.group(2).replace("\\|", "|"),
                                                      "%d day(s)" % days if days is not None else "since " + m.group(1)))
    section("Waiting on someone or something", waiting)
    section("No next step", [tag(n, r) + ", at " + show(r) for n, r in entries
                             if r["gate"] in ISSUE_GATES and not r["next"].strip()])
    section("No priority", [tag(n, r) + ", at " + show(r) for n, r in entries
                            if r["gate"] in ISSUE_GATES and not r["priority"].strip()])
    stale = []
    for n, r in entries:
        if r["gate"] in QUIET_GATES:
            continue
        last = last_activity(vault, n, r)
        days = days_since(last) if last else None
        if last is None:
            stale.append("%s, at %s: no dated activity on record" % (tag(n, r), show(r)))
        elif days is not None and days >= args.stale_days:
            stale.append("%s, at %s: last activity %s, %d days ago" % (tag(n, r), show(r), last, days))
    section("Untouched for %d days or more" % args.stale_days, stale)
    section("Legacy or unrecognized gate names", ["%s: %s" % (tag(n, r), r["raw"]) for n, r in entries
                                                  if r["legacy"] or r["gate"] is None])
    if board_items is not None:
        linked, differs = set(), []
        for n, r in entries:
            ref = parse_ref(r["board"], board.owner)
            if ref is None:
                continue
            linked.add((ref[0].lower(), ref[1]))
            try:
                item = board.item(ref)
            except BoardError:
                differs.append("%s: linked to %s, which is not on the board" % (tag(n, r), r["board"]))
                continue
            if item.get("gate") != show(r):
                differs.append("%s: board says %s, agenda says %s" % (tag(n, r), item.get("gate"), show(r)))
            if r["priority"] and item.get("priority") != r["priority"]:
                differs.append("%s: board priority %s, agenda priority %s"
                               % (tag(n, r), item.get("priority"), r["priority"]))
        section("Board and agenda disagree", differs)
        only = []
        for item in board_items:
            content = item.get("content") or {}
            key = (str(content.get("repository", "")).lower(), content.get("number"))
            if key not in linked:
                only.append("%s (%s#%s), board gate %s: no agenda row links to it"
                            % (item.get("title"), content.get("repository"), content.get("number"),
                               item.get("gate")))
        section("On the board only", only)
        section("Past Explore with no board issue", [tag(n, r) + ", at " + show(r) for n, r in entries
                                                     if r["gate"] in ISSUE_GATES and not r["board"].strip()])

    out += ["## Needs attention", ""] + (attention or ["Nothing needs attention.", ""])
    print("\n".join(out).rstrip())
    return 0


# ---------- first-run setup ----------

def board_fields():
    return [
        ("Gate", "SINGLE_SELECT", core.ALL_GATES),
        ("Priority", "SINGLE_SELECT", PRIORITIES),
        ("Type", "SINGLE_SELECT", item_types()),
        ("Next Action", "TEXT", None),
    ]


def git_bash():
    """Where Git Bash is on Windows, or None. Hooks run in it."""
    named = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if named and Path(named).is_file():
        return Path(named)
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base and (Path(base) / "Git" / "bin" / "bash.exe").is_file():
            return Path(base) / "Git" / "bin" / "bash.exe"
    found = shutil.which("bash")
    # The bash in System32 belongs to the Windows Subsystem for Linux, not Git.
    if found and "system32" not in found.lower():
        return Path(found)
    return None


def gh_state():
    """(installed, signed_in, login, has_project_scope or None if unknown, detail)."""
    if shutil.which("gh") is None:
        return False, False, None, None, "the gh command is not installed or not on PATH"
    try:
        login = run_gh("api", "user", "--jq", ".login").strip()
    except BoardError as err:
        return True, False, None, None, str(err)
    scope = None
    try:
        exe = shutil.which("gh")
        done = subprocess.run([exe, "auth", "status"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30)
        m = re.search(r"Token scopes:(.*)", (done.stdout or "") + (done.stderr or ""))
        if m:
            scopes = set(re.findall(r"[\w:]+", m.group(1)))
            scope = bool(scopes & {"project", "read:project"}) and "project" in scopes
    except (OSError, subprocess.TimeoutExpired):
        pass
    return True, True, login, scope, ""


def board_field_report(board):
    """Lines describing what the board's fields lack; empty when it is ready."""
    data = json.loads(run_gh("project", "field-list", board.number, "--owner", board.owner,
                             "--format", "json"))
    have = {f["name"]: f for f in data["fields"]}
    lacking = []
    for name, kind, options in board_fields():
        if name not in have:
            lacking.append("field '%s' is missing" % name)
        elif options:
            names = {o["name"] for o in have[name].get("options") or []}
            gone = [o for o in options if o not in names]
            if gone:
                lacking.append("field '%s' lacks option(s): %s" % (name, ", ".join(gone)))
    return lacking


def cmd_setup_check(args):
    """Read-only report of what is set up and what is not. Changes nothing."""
    ok = True

    def line(state, text):
        print("[%s] %s" % (state, text))

    line("ok", "Python %d.%d" % sys.version_info[:2])
    cfg_path = config_file()
    try:
        cfg = load_config()
    except GateError as err:
        cfg = {}
        ok = False
        line("FIX", str(err))
    if cfg_path.is_file():
        line("ok", "settings file: %s" % posix(cfg_path))
    else:
        ok = False
        line("TODO", "no settings file at %s. Create it with: gate.py setup --vault \"<folder>\""
             % posix(cfg_path))
    vault = vault_path()
    if (vault / "Gate Ledger.md").is_file():
        line("ok", "vault: %s (%d project(s) registered)" % (posix(vault), len(registry(vault))))
    elif cfg.get("vault"):
        line("ok", "vault: %s (empty until the first project is registered with gate.py init)" % posix(vault))
    else:
        line("TODO", "vault folder not chosen; the default would be %s" % posix(vault))
    if (vault / CONFIG_NOTE).is_file():
        line("ok", "types (%s): %s; default %s" % (CONFIG_NOTE, ", ".join(item_types(vault)), item_types(vault)[0]))
    elif cfg.get("vault"):
        line("TODO", "%s is missing from the vault. Re-create it with: gate.py setup --vault \"%s\""
             % (CONFIG_NOTE, posix(vault)))
    if cfg.get("general"):
        line("ok", "general project for items with no folder: %s" % cfg["general"])
    else:
        line("optional", "no general project folder set (gate.py setup --general \"<folder>\")")

    if os.name == "nt":
        if git_bash():
            line("ok", "Git Bash: found at %s (the plugin's hooks run in it)" % posix(git_bash()))
        else:
            ok = False
            line("TODO", "Git Bash is not installed, so the plugin's hooks will not run and nothing guards "
                 "edits. The user installs Git for Windows: winget install Git.Git (or from "
                 "https://git-scm.com/download/win), then restarts Claude Code")
    installed, signed_in, login, scope, detail = gh_state()
    board_cfg = cfg.get("board") if isinstance(cfg.get("board"), dict) else None
    if not installed:
        line("optional" if not board_cfg else "FIX",
             "GitHub: %s. The board is optional; without it, tracking is markdown only. "
             "Install from https://cli.github.com" % detail)
    elif not signed_in:
        line("optional" if not board_cfg else "FIX",
             "GitHub: gh is installed but not signed in (%s). The user runs: gh auth login" % detail[:160])
    else:
        line("ok", "GitHub: gh is signed in as %s" % login)
        if scope is False:
            line("TODO", "GitHub: the sign-in lacks the 'project' permission that boards need. "
                 "The user runs: gh auth refresh -s project")
        elif scope is None:
            line("note", "GitHub: could not read the sign-in's permissions; boards need 'project'")
    if board_cfg and installed and signed_in:
        board = get_board()
        if board is None:
            ok = False
            line("FIX", "board settings need both \"owner\" and \"project\"")
        else:
            try:
                lacking = board_field_report(board)
                if lacking:
                    ok = False
                    line("TODO", "%s: %s. Add them with: gate.py board-setup --board-project %s"
                         % (board.label(), "; ".join(lacking), board.number))
                else:
                    line("ok", "%s, owned by %s, has the fields it needs" % (board.label(), board.owner))
                live = board_title(board.owner, board.number)
                if live and live != board.title:
                    line("note", "the board is titled \"%s\" on GitHub but saved here as %s. To update: "
                         "gate.py setup --board-title \"%s\""
                         % (live, "\"%s\"" % board.title if board.title else "untitled", live))
                others = [b for b in list_boards(board.owner)
                          if not b["closed"] and str(b["number"]) != board.number]
                if others:
                    line("note", "%s has %d other open board(s); %s is the one in use. "
                         "gate.py boards lists them" % (board.owner, len(others), board.label()))
                if board.repo:
                    repo = board.repo if "/" in board.repo else "%s/%s" % (board.owner, board.repo)
                    try:
                        run_gh("repo", "view", repo, "--json", "name")
                        line("ok", "repository for new issues: %s" % repo)
                    except BoardError:
                        ok = False
                        line("FIX", "repository for new issues, %s, cannot be read" % repo)
                else:
                    line("TODO", "no repository for new issues. Set one with: gate.py setup --repo <name>")
            except BoardError as err:
                ok = False
                line("FIX", "%s cannot be read: %s" % (board.label(), err))
    elif not board_cfg:
        line("optional", "no board configured. To make one: gate.py board-setup --title \"<name>\" "
             "--repo <repository>")
    print("Setup is complete." if ok else "Setup is not complete: see TODO and FIX above.")
    return 0 if ok else 4


def cmd_setup(args):
    """Write the settings file. Only the values given are changed."""
    path = config_file()
    cfg = load_config()
    if args.vault:
        cfg["vault"] = posix(Path(args.vault).expanduser().resolve())
    if args.general:
        cfg["general"] = posix(Path(args.general).expanduser().resolve())
    board = dict(cfg.get("board") or {})
    if args.owner:
        board["owner"] = args.owner
    changed_board = bool(args.owner or args.board_project)
    if args.board_project:
        board["project"] = args.board_project
    if args.repo:
        board["repo"] = args.repo
    if changed_board:
        # A different board: the old saved name no longer applies. Read the new one.
        board.pop("title", None)
        if board.get("owner") and board.get("project"):
            try:
                title = board_title(board["owner"], board["project"])
                if title:
                    board["title"] = title
            except BoardError:
                print("Could not read the board's title from GitHub; saved without one. "
                      "Set it with: gate.py setup --board-title \"<name>\"")
    if args.board_title:
        board["title"] = args.board_title
    if args.no_board:
        board = {}
    if board:
        cfg["board"] = board
    else:
        cfg.pop("board", None)
    if not cfg:
        raise GateError("Nothing to write. Give at least --vault \"<folder>\".")
    write_text(path, json.dumps(cfg, indent=2) + "\n")
    if cfg.get("vault"):
        Path(cfg["vault"]).mkdir(parents=True, exist_ok=True)
        if ensure_config_note(Path(cfg["vault"])):
            print("Created %s for the user's types." % posix(Path(cfg["vault"]) / CONFIG_NOTE))
    print("Wrote %s:" % posix(path))
    print(json.dumps(cfg, indent=2))
    return 0


def cmd_boards(args):
    """Read-only: the boards an owner has, and which one is in use."""
    cfg = load_config().get("board") or {}
    owner = args.owner or cfg.get("owner")
    try:
        if not owner:
            owner = run_gh("api", "user", "--jq", ".login").strip()
        boards = list_boards(owner)
    except BoardError as err:
        sys.stderr.write("gate: could not list boards: %s\n" % err)
        return 6
    if not boards:
        print("%s has no boards." % owner)
        return 0
    same_owner = str(cfg.get("owner", "")).lower() == owner.lower()
    for b in sorted(boards, key=lambda b: b["number"] or 0):
        marks = []
        if b["closed"]:
            marks.append("closed")
        if same_owner and str(b["number"]) == str(cfg.get("project")):
            marks.append("in use")
        print("#%s  %s%s" % (b["number"], b["title"], "  (%s)" % ", ".join(marks) if marks else ""))
    if not any(same_owner and str(b["number"]) == str(cfg.get("project")) for b in boards):
        print("None of these is in use. To use one: gate.py setup --owner %s --board-project <number>" % owner)
    return 0


def cmd_board_setup(args):
    """Create a GitHub Projects board with the fields gate needs, or add missing fields to one."""
    installed, signed_in, login, scope, detail = gh_state()
    if not installed or not signed_in:
        raise GateError("GitHub is not ready: %s. Run gate.py setup-check." % detail)
    owner = args.owner or login
    try:
        if args.board_project:
            number = str(args.board_project)
            title = board_title(owner, number) or args.title
            print("Using existing project #%s%s of %s." % (number, ' "%s"' % title if title else "", owner))
        else:
            if not args.title:
                raise GateError("Give --title \"<board name>\" for a new board, or --board-project <number> "
                                "to prepare an existing one.")
            same = [b for b in list_boards(owner) if not b["closed"] and b["title"] == args.title]
            if same:
                raise GateError("%s already has an open board titled \"%s\" (%s). Nothing was created. "
                                "To use it pass --board-project <number>; otherwise choose another title."
                                % (owner, args.title, ", ".join("#%s" % b["number"] for b in same)))
            made = json.loads(run_gh("project", "create", "--owner", owner, "--title", args.title,
                                     "--format", "json"))
            number = str(made["number"])
            title = args.title
            print("Created project #%s '%s' for %s: %s" % (number, args.title, owner, made.get("url", "")))
        data = json.loads(run_gh("project", "field-list", number, "--owner", owner, "--format", "json"))
        have = {f["name"]: f for f in data["fields"]}
        for name, kind, options in board_fields():
            if name in have:
                names = {o["name"] for o in have[name].get("options") or []}
                gone = [o for o in (options or []) if o not in names]
                if gone:
                    print("Field '%s' exists but lacks: %s. Add these options on the board by hand; "
                          "this command does not alter an existing field." % (name, ", ".join(gone)))
                else:
                    print("Field '%s' already exists." % name)
                continue
            call = ["project", "field-create", number, "--owner", owner, "--name", name, "--data-type", kind]
            if options:
                call += ["--single-select-options", ",".join(options)]
            run_gh(*call)
            print("Added field '%s'%s." % (name, " (%s)" % ", ".join(options) if options else ""))
    except BoardError as err:
        sys.stderr.write("gate: board setup stopped: %s\n" % err)
        if "scope" in str(err).lower() or "permission" in str(err).lower():
            sys.stderr.write("gate: the sign-in may lack the 'project' permission. "
                             "The user runs: gh auth refresh -s project\n")
        return 6
    cfg = load_config()
    board = {"owner": owner, "project": int(number)}
    if title:
        board["title"] = title
    repo = args.repo or (cfg.get("board") or {}).get("repo")
    if repo:
        board["repo"] = repo
    cfg["board"] = board
    write_text(config_file(), json.dumps(cfg, indent=2) + "\n")
    print("Saved %s in %s." % (Board(board).label(), posix(config_file())))
    if not repo:
        print("No repository for new issues yet. Set one with: gate.py setup --repo <name>")
    print("To see items by gate, open the board in a browser, add a Board view and group it by Gate.")
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    parser = argparse.ArgumentParser(description="Gate transitions and the gate vault.")
    sub = parser.add_subparsers(dest="command", required=True)

    def issue_args(p):
        p.add_argument("--charter", help="approved one-paragraph charter for the board issue")
        p.add_argument("--type", help="type for a new issue (default: the first in Configuration.md)")
        p.add_argument("--repo", help="repository for a new issue (default: the board's)")
        p.add_argument("--no-issue", action="store_true", help="do not create a board issue")

    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--project", help="project folder (default: the current folder)")
        p.set_defaults(func=func)
        return p

    p = add("init", cmd_init, "register a project; create AGENDA.md, PLAN.md, DECISIONS.md if missing")
    p.add_argument("--name", help="project name in the vault (default: the folder name)")
    p = add("add", cmd_add, "open a new item at a gate")
    p.add_argument("item")
    p.add_argument("--gate", default="Explore")
    p.add_argument("--next", help="Next step text")
    p.add_argument("--note", help="note for the gate record")
    p.add_argument("--priority", help="Now, Soon, Later or none")
    issue_args(p)
    p = add("move", cmd_move, "move an item to a gate")
    p.add_argument("item")
    p.add_argument("gate")
    p.add_argument("--next", help="new Next step text")
    p.add_argument("--note", help="note for the gate record")
    p.add_argument("--priority", help="Now, Soon, Later or none (asked for on entering Discuss)")
    p.add_argument("--ack-skip", action="store_true",
                   help="proceed after the skip warnings were put to the user")
    issue_args(p)
    p = add("next", cmd_next, "overwrite an item's next step (agenda and board)")
    p.add_argument("item")
    p.add_argument("text", nargs="?", help="the single current next step")
    p.add_argument("--waiting", help="who or what the item is waiting on; written as WAITING(date): ...")
    p = add("log", cmd_log, "record something that happened (vault log, and the issue if linked)")
    p.add_argument("item")
    p.add_argument("text", help="what happened, past tense, one to three sentences")
    p.add_argument("--pointer", help="file, decision title or link that holds the substance")
    p.add_argument("--date", help="YYYY-MM-DD if not today")
    p = add("board-create", cmd_board_create, "create the board issue for an item that has reached Discuss")
    p.add_argument("item")
    p.add_argument("--charter", required=True, help="the approved one-paragraph charter")
    p.add_argument("--type", help="type (default: the first in Configuration.md)")
    p.add_argument("--repo", help="repository for the issue (default: the board's)")
    p = add("priority", cmd_priority, "set an item's priority")
    p.add_argument("item")
    p.add_argument("value", help="Now, Soon, Later or none")
    p = add("board-link", cmd_board_link, "link an item to its issue on the board")
    p.add_argument("item")
    p.add_argument("ref", help="<repo>#<number>, such as tracker#9")
    p = add("board-check", cmd_board_check, "compare linked items with the board (read-only)")
    p.add_argument("--all", action="store_true", help="every registered project")
    p = add("board-push", cmd_board_push, "set the board to the record for one linked item")
    p.add_argument("item")
    add("migrate", cmd_migrate, "rename legacy Act to Execute; list Done items for ruling")
    p = add("sync", cmd_sync, "refresh the vault notes and report drift")
    p.add_argument("--all", action="store_true", help="every registered project")
    p.add_argument("--adopt", action="store_true", help="record AGENDA.md's gates where they differ")
    p = add("review", cmd_review, "read-only summary of all projects and the board")
    p.add_argument("--stale-days", type=int, default=7, help="days without activity that count as stale")
    p = add("setup-check", cmd_setup_check, "read-only report of what is set up")
    p = add("setup", cmd_setup, "write the settings file")
    p.add_argument("--vault", help="folder for the gate vault")
    p.add_argument("--general", help="project folder for items that have no folder of their own")
    p.add_argument("--owner", help="GitHub user or organization that owns the board")
    p.add_argument("--board-project", type=int, help="the board's project number")
    p.add_argument("--repo", help="repository where new issues are created")
    p.add_argument("--board-title", help="the board's name, when it cannot be read from GitHub")
    p.add_argument("--no-board", action="store_true", help="remove the board from the settings")
    p = add("boards", cmd_boards, "list an owner's boards and mark the one in use (read-only)")
    p.add_argument("--owner", help="GitHub user or organization (default: the configured board's owner)")
    p = add("board-setup", cmd_board_setup, "create a board with the needed fields, or add them to one")
    p.add_argument("--title", help="name for a new board")
    p.add_argument("--owner", help="GitHub user or organization (default: the signed-in user)")
    p.add_argument("--board-project", type=int, help="prepare this existing project instead of creating one")
    p.add_argument("--repo", help="repository where new issues are created")
    p = add("status", cmd_status, "print current gates")
    p.add_argument("--all", action="store_true", help="every registered project")

    args = parser.parse_args()
    try:
        return args.func(args)
    except GateError as err:
        sys.stderr.write("gate: %s\n" % err)
        return 1


if __name__ == "__main__":
    sys.exit(main())
