"""Find tasks in Markdown and read their Obsidian Tasks emoji metadata.

The metadata grammar is a port of `DefaultTaskSerializer.ts` and
`TaskRegularExpressions.ts` from https://github.com/obsidian-tasks-group/obsidian-tasks
(MIT licence). The plugin strips fields from the end of the line until nothing more
matches, so any unrecognised text hides every field before it. That is reproduced
here, because a script that disagreed with Obsidian would be worse than one that
shares its blind spots; `Task.problems` reports what was hidden.

The plugin takes list structure from Obsidian itself. Here a scanner stands in for it,
following the block-structure algorithm in the appendix of the CommonMark specification
(https://spec.commonmark.org/0.31.2/#appendix-a-parsing-strategy), which decides
whether a line is a task and what it is nested under.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from textwrap import dedent
from typing import Any

from .model import Priority, Status, Task

_PRIORITIES = {
    "🔺": Priority.HIGHEST,
    "⏫": Priority.HIGH,
    "🔼": Priority.MEDIUM,
    "🔽": Priority.LOW,
    "⏬": Priority.LOWEST,
}

# Any other symbol counts as to-do, as it does in the plugin.
_STATUSES = {
    " ": Status.TODO,
    "/": Status.IN_PROGRESS,
    "x": Status.DONE,
    "-": Status.CANCELLED,
}

_ID = r"[a-zA-Z0-9_-]+"
_DATE = r"([0-9]{4}-[0-9]{2}-[0-9]{2})"


def _field(symbols: str, value: str = "") -> re.Pattern[str]:
    # Some keyboards add an invisible variation selector (U+FE0F) after the emoji.
    return re.compile(symbols + "\ufe0f?" + (f" *{value}" if value else "") + r"\Z")


_DATE_FIELDS = {
    "done": _field("✅", _DATE),
    "cancelled": _field("❌", _DATE),
    "due": _field("[📅📆🗓]", _DATE),
    "scheduled": _field("[⏳⌛]", _DATE),
    "start": _field("🛫", _DATE),
    "created": _field("➕", _DATE),
}
_TAG = r"(?:^|\s)(#[^ !@#$%^&*(),.?\":{}|<>]+)"
_TAGS = re.compile(_TAG)

# In the plugin's order, which matters: tags may contain emoji, so `#a🆔b` is all tag.
# Two patterns are written differently from the plugin's, which can take exponential
# (dependencies) or quadratic (recurrence) time to reject a malformed line.
_FIELDS = {
    "priority": _field("([🔺⏫🔼🔽⏬])"),
    **_DATE_FIELDS,
    "recurrence": re.compile("🔁\ufe0f?([a-zA-Z0-9, !]+)\\Z"),
    "on_completion": _field("🏁", "([a-zA-Z]+)"),
    "tag": re.compile(_TAG + r"\Z"),
    "id": _field("🆔", f"({_ID})"),
    "depends_on": _field("⛔", f"({_ID}(?: *, *{_ID})*)"),
}
# The plugin gives up after this many passes over the fields.
_MAX_PASSES = 21
_ANY_SYMBOL = re.compile("[🔺⏫🔼🔽⏬✅❌📅📆🗓⏳⌛🛫➕🔁🏁🆔⛔]")

_BLOCK_LINK = re.compile(r" (\^[a-zA-Z0-9-]+)\Z")

# The space after the brackets keeps out links with one-character text, `- [a](url)`.
_TASK = re.compile(r"[\s>]*(?:[-*+]|[0-9]+[.)]) +\[(.)\](?=\s|\Z) *(.*)")

# Block structure. These are matched after indentation has been removed.
_PREFIX = re.compile(r"[ \t>*+\-0-9.)]*")
_LIST_MARKER = re.compile(r"(?:[-*+]|([0-9]{1,9})[.)])(?= |\Z)")
_CHECKBOX = re.compile(r"\[.\](?=\s|\Z)")
_FENCE = re.compile(r"(`{3,})[^`]*\Z|(~{3,})")
_HEADING = re.compile(r"#{1,6}(?:[ \t]+(.*?))??(?:[ \t]+#+)?[ \t]*\Z")
_SETEXT_UNDERLINE = re.compile(r"(?:=+|-+)[ \t]*\Z")
_THEMATIC_BREAK = re.compile(r"([-*_])(?:[ \t]*\1){2,}[ \t]*\Z")
# Openings of HTML blocks, each with the text that closes it. None means a blank line.
_HTML_BLOCKS = [
    (
        re.compile(r"<(?:pre|script|style|textarea)(?=[\s>]|\Z)", re.IGNORECASE),
        re.compile(r"</(?:pre|script|style|textarea)>", re.IGNORECASE),
    ),
    (re.compile(r"<!--"), re.compile(r"-->")),
    (
        re.compile(
            r"</?(?:address|article|aside|blockquote|body|center|dd|details|dialog|dir|div|dl|dt"
            r"|fieldset|figcaption|figure|footer|form|h[1-6]|header|hr|html|iframe|legend|li|link"
            r"|main|menu|nav|ol|p|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr"
            r"|ul)(?=\s|/?>|\Z)",
            re.IGNORECASE,
        ),
        None,
    ),
]
# Any other tag also opens a block if it is alone on its line, but not mid-paragraph.
_LONE_TAG = re.compile(
    r"(?:</[a-z][a-z0-9-]*\s*>"
    r"|<[a-z][a-z0-9-]*(?:\s+[a-z_:][\w.:-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*\s*/?>)"
    r"\s*\Z",
    re.IGNORECASE,
)


def parse_vault(root: str | Path, glob: str = "*.md") -> list[Task]:
    """Return the tasks in every file under `root` whose name matches `glob`.

    Hidden files and folders, such as `.obsidian` and `.trash`, are skipped. Tasks are
    ordered by path, then by line.
    """
    root = Path(root).expanduser()
    if not root.is_dir():
        # rglob yields nothing for a missing folder, which would read as "no tasks".
        raise NotADirectoryError(f"not a folder: {root}")
    paths = sorted(
        path
        for path in root.rglob(glob)
        if path.is_file() and not any(part.startswith(".") for part in path.relative_to(root).parts)
    )
    return [task for path in paths for task in parse_file(path)]


def parse_file(path: str | Path) -> list[Task]:
    """Return the tasks in one UTF-8 Markdown file.

    Undecodable bytes are replaced rather than raising, so that one damaged note does
    not stop a scan of the whole vault.
    """
    path = Path(path).expanduser()
    return parse_text(path.read_text(encoding="utf-8-sig", errors="replace"), path)


def parse_text(text: str, path: str | Path | None = None) -> list[Task]:
    """Return the tasks in a Markdown document. `path` is only recorded on them."""
    path = None if path is None else Path(path)
    return [
        Task(
            **values,
            path=path,
            line=found.line,
            heading=found.heading,
            raw=found.raw,
            notes=tuple(dedent("\n".join(found.notes)).split("\n") if found.notes else ()),
            parent_line=found.parent_line,
        )
        for found in _scan(text)
        if (values := _parse_task(found.raw)) is not None
    ]


def parse_line(line: str) -> Task | None:
    """Parse one line, or return None if it is not a task."""
    line = line.rstrip("\r\n")
    values = _parse_task(line)
    return None if values is None else Task(**values, raw=line)


# --- Metadata within a line ---------------------------------------------------------


def _parse_task(line: str) -> dict[str, Any] | None:
    """Read a task line into `Task` fields, or return None if it is not a task."""
    match = _TASK.match(line)
    if match is None:
        return None
    symbol, body = match[1], match[2].strip()
    values: dict[str, Any] = {
        "status_symbol": symbol,
        "status": _STATUSES.get(symbol, Status.TODO),
    }
    problems = []
    if symbol not in _STATUSES:
        problems.append(f"unknown status treated as to-do: [{symbol}]")

    if link := _BLOCK_LINK.search(body):
        values["block_link"] = link[1]
        body = body[: link.start()].strip()

    found, description = _strip_fields(body, problems)
    for name, text in found.items():
        if name in _DATE_FIELDS:
            values[name] = _read_date(name, text, problems)
        elif name == "priority":
            values[name] = _PRIORITIES[text]
        elif name == "depends_on":
            values[name] = tuple(part.strip() for part in text.split(","))
        elif name == "on_completion":
            if text.lower() in ("keep", "delete"):
                values[name] = text.lower()
            else:
                problems.append(f"unknown on_completion action: {text}")
        elif text.strip():
            values[name] = text.strip()

    if hidden := list(dict.fromkeys(_ANY_SYMBOL.findall(description))):
        problems.append(f"not read as metadata: {' '.join(hidden)}")

    values["description"] = description
    values["tags"] = tuple(tag.strip() for tag in _TAGS.findall(description))
    values["problems"] = tuple(problems)
    return values


def _read_date(name: str, text: str, problems: list[str]) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        problems.append(f"invalid {name} date: {text}")
        return None


def _strip_fields(body: str, problems: list[str]) -> tuple[dict[str, str], str]:
    """Remove fields from the end of `body`; return their text and the description."""
    found: dict[str, str] = {}
    # Tags may sit among the fields. They belong to the description, so they are set
    # aside and put back afterwards.
    trailing_tags: list[str] = []
    for _ in range(_MAX_PASSES):
        matched = False
        for name, pattern in _FIELDS.items():
            match = pattern.search(body)
            if match is None:
                continue
            matched = True
            body = body[: match.start()].strip()
            if name == "tag":
                trailing_tags.append(match[1])
                continue
            if name in found:
                # Stripping runs right to left, so the leftmost value wins.
                problems.append(f"repeated {name}: ignored {found[name].strip()}")
                if name in _DATE_FIELDS:
                    _read_date(name, found[name], problems)
            found[name] = match[1]
        if not matched:
            break
    return found, " ".join([body, *reversed(trailing_tags)] if body else reversed(trailing_tags))


# --- Document structure -------------------------------------------------------------


@dataclass
class _Found:
    """A task line and its surroundings."""

    line: int
    raw: str
    heading: str | None
    parent_line: int | None
    notes: list[str] = field(default_factory=list)


@dataclass
class _Quote:
    """An open block quote."""


@dataclass
class _Item:
    """An open list item."""

    width: int
    """Columns from the edge of the enclosing container to the item's content."""
    empty: bool
    """Whether nothing has followed the marker yet; a blank line then ends the item."""
    task: _Found | None = None


def _scan(text: str) -> list[_Found]:
    """Return the task lines, skipping front matter, code, and HTML."""
    # Not splitlines(), which also breaks on characters that Obsidian does not, and
    # would put the line numbers out.
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    skip = _front_matter_length(lines)
    scanner = _Scanner()
    for number, raw in enumerate(lines[skip:], skip + 1):
        scanner.feed(number, raw)
    return scanner.tasks


class _Scanner:
    """Tracks which Markdown blocks are open, one line at a time.

    `containers` holds the open quotes and list items, outermost first. At most one of
    `fence`, `html`, and `paragraph` is active, and it lies in the innermost container.
    """

    def __init__(self) -> None:
        self.tasks: list[_Found] = []
        self.heading: str | None = None
        self.containers: list[_Quote | _Item] = []
        self.fence: str | None = None
        self.html = False
        self.html_end: re.Pattern[str] | None = None
        self.paragraph: list[str] = []

    def feed(self, number: int, raw: str) -> None:
        """Process one line."""
        # With tabs in the prefix expanded, columns and string positions are the same.
        prefix = _PREFIX.match(raw)[0]  # type: ignore[index]  # Always matches.
        line = prefix.expandtabs(4) + raw[len(prefix) :]
        if not line.strip(" \t"):
            line = ""

        ends = self._match_containers(line)
        position = ends[-1] if ends else 0
        continues = len(ends) == len(self.containers)

        if (self.fence or self.html) and continues:
            self._add_note(line, ends)
            self._continue_literal(line[position:])
            return
        self.fence = None
        self.html = False

        opened = False
        while True:
            rest = line[position:].lstrip(" ")
            indent = len(line) - position - len(rest)
            in_paragraph = bool(self.paragraph) and continues and not opened
            if not rest:
                self._close(ends)
                return
            if indent >= 4:
                if not self.paragraph or opened:
                    self._close(ends)  # Indented code.
                    self._add_note(line, ends)
                    return
                break
            if rest[0] == ">":
                self._close(ends)
                if not opened:
                    self._add_note(line, ends)
                position += indent + (2 if rest[1:2] == " " else 1)
                self.containers.append(_Quote())
            elif self._open_leaf(rest, in_paragraph, line, ends, opened):
                return
            elif marker := self._list_marker(rest, in_paragraph):
                self._close(ends)
                content = rest[marker:].lstrip(" ")
                padding = len(rest) - marker - len(content)
                # Five or more spaces mean the item starts with indented code.
                padding = padding if content and padding <= 4 else 1
                item = _Item(indent + marker + padding, empty=not content)
                # The plugin's own pattern allows only quote markers before the bullet.
                if _CHECKBOX.match(rest[marker + padding :]) and _TASK.match(raw):
                    parent = self._innermost_task()
                    item.task = _Found(number, raw, self.heading, parent.line if parent else None)
                    self.tasks.append(item.task)
                elif not opened:
                    self._add_note(line, ends)
                position += item.width
                self.containers.append(item)
            else:
                break
            ends.append(position)
            opened = True

        # Paragraph text. Without a blank line before it, it continues an open paragraph
        # even when it is not indented to match ("lazy continuation").
        if not self.paragraph or opened:
            self._close(ends)
        if not opened:
            self._add_note(line, ends)
        self.paragraph.append(rest.rstrip())

    def _match_containers(self, line: str) -> list[int]:
        """Return the content position in each open container that `line` continues."""
        ends: list[int] = []
        position = 0
        for container in self.containers:
            rest = line[position:].lstrip(" ")
            indent = len(line) - position - len(rest)
            if isinstance(container, _Quote):
                if indent >= 4 or not rest.startswith(">"):
                    break
                position += indent + (2 if rest[1:2] == " " else 1)
            elif not rest:
                if container.empty:
                    break
                position = len(line)
            elif indent >= container.width:
                position += container.width
                container.empty = False
            else:
                break
            ends.append(position)
        return ends

    def _continue_literal(self, content: str) -> None:
        """Process a line inside a code fence or HTML block, which may close it."""
        if self.fence:
            closing = content.strip(" \t")
            indent = len(content) - len(content.lstrip(" "))
            if indent < 4 and closing.startswith(self.fence) and not closing.strip(self.fence[0]):
                self.fence = None
        elif self.html_end.search(content) if self.html_end else not content.strip():
            self.html = False

    def _open_leaf(
        self, rest: str, in_paragraph: bool, line: str, ends: list[int], opened: bool
    ) -> bool:
        """Handle a heading, thematic break, code fence, or HTML block, if `rest` is one."""
        fence = _FENCE.match(rest)
        heading = _HEADING.match(rest)
        html = next((end for start, end in _HTML_BLOCKS if start.match(rest)), False)
        if html is False and not self.paragraph and _LONE_TAG.match(rest):
            html = None
        underline = in_paragraph and _SETEXT_UNDERLINE.match(rest)
        if not (fence or heading or underline or html is not False or _THEMATIC_BREAK.match(rest)):
            return False
        if underline:
            self.heading = " ".join(self.paragraph)
        self._close(ends)
        if not opened:
            self._add_note(line, ends)
        if fence:
            self.fence = fence[1] or fence[2]
        elif heading:
            self.heading = heading[1] or ""
        elif html is not False:
            self.html_end = html
            self.html = html is None or not html.search(rest)
        return True

    @staticmethod
    def _list_marker(rest: str, in_paragraph: bool) -> int:
        """Return the length of the list marker that starts `rest`, or 0."""
        marker = _LIST_MARKER.match(rest)
        if marker is None:
            return 0
        # Only a non-empty item, numbered 1 if at all, can interrupt a paragraph.
        blank = not rest[marker.end() :].strip()
        if in_paragraph and (blank or (marker[1] and int(marker[1]) != 1)):
            return 0
        return marker.end()

    def _close(self, ends: list[int]) -> None:
        """Close the containers that the line does not continue, and any paragraph."""
        del self.containers[len(ends) :]
        self.paragraph = []

    def _innermost_task(self) -> _Found | None:
        items = (c for c in reversed(self.containers) if isinstance(c, _Item) and c.task)
        return next((item.task for item in items), None)

    def _add_note(self, line: str, ends: list[int]) -> None:
        """Attach a line to the innermost open task, if there is one."""
        for index in range(len(self.containers) - 1, -1, -1):
            container = self.containers[index]
            if isinstance(container, _Item) and container.task:
                # A lazy continuation does not reach the item's own indentation.
                note = line[ends[index] :] if index < len(ends) else line.lstrip(" ")
                if note.strip():
                    container.task.notes.append(note.rstrip())
                return


def _front_matter_length(lines: list[str]) -> int:
    """Number of lines taken up by YAML front matter, or 0 if there is none."""
    if lines[0].rstrip() != "---":
        return 0
    for index, line in enumerate(lines[1:], 2):
        if line.rstrip() == "---":
            return index
    return 0
