"""Find tasks in Markdown and read their Obsidian Tasks emoji metadata.

The metadata grammar is a port of `DefaultTaskSerializer.ts` and
`TaskRegularExpressions.ts` from https://github.com/obsidian-tasks-group/obsidian-tasks
(MIT licence). The plugin strips fields from the end of the line until nothing more
matches, so any unrecognised text hides every field before it. That is reproduced
here, because a script that disagreed with Obsidian would be worse than one that
shares its blind spots; `Task.problems` reports what was hidden.

The plugin takes list structure from Obsidian itself. Here a line scanner stands in for
it, covering the parts of CommonMark that decide whether a line is a task and what it
is nested under.
"""

import re
from collections.abc import Iterator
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
_FIELDS = {
    "priority": _field("([🔺⏫🔼🔽⏬])"),
    **_DATE_FIELDS,
    "recurrence": _field("🔁", "([a-zA-Z0-9, !]+)"),
    "on_completion": _field("🏁", "([a-zA-Z]+)"),
    "id": _field("🆔", f"({_ID})"),
    "depends_on": _field("⛔", f"({_ID}(?: *, *{_ID} *)*)"),
}
_ANY_SYMBOL = re.compile("[🔺⏫🔼🔽⏬✅❌📅📆🗓⏳⌛🛫➕🔁🏁🆔⛔]")

_TAG = r"(?:^|\s)(#[^ !@#$%^&*(),.?\":{}|<>]+)"
_TAGS = re.compile(_TAG)
_LAST_TAG = re.compile(_TAG + r"\Z")
_BLOCK_LINK = re.compile(r" (\^[a-zA-Z0-9-]+)\Z")

# The space after the brackets keeps out links with one-character text, `- [a](url)`.
_TASK = re.compile(r"[\s>]*(?:[-*+]|[0-9]+[.)]) +\[(.)\](?=\s|\Z) *(.*)")
_LIST_ITEM = re.compile(r"(?:[-*+]|[0-9]+[.)])(?=\s|\Z)")
_QUOTE = re.compile(r"[\s>]*> ?")
_FENCE = re.compile(r"(`{3,}(?=[^`]*\Z)|~{3,})")
_HEADING = re.compile(r"#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*\Z")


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
            try:
                values[name] = date.fromisoformat(text)
            except ValueError:
                problems.append(f"invalid {name} date: {text}")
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
    values["tags"] = tuple(_TAGS.findall(description))
    values["problems"] = tuple(problems)
    return values


def _strip_fields(body: str, problems: list[str]) -> tuple[dict[str, str], str]:
    """Remove fields from the end of `body`; return their text and the description."""
    found: dict[str, str] = {}
    trailing_tags: list[str] = []
    matched = True
    while matched:
        matched = False
        for name, pattern in _FIELDS.items():
            if match := pattern.search(body):
                if name in found:
                    # Stripping runs right to left, so the leftmost value wins.
                    problems.append(f"repeated {name}: ignored {found[name].strip()}")
                found[name] = match[1]
                body = body[: match.start()].strip()
                matched = True
        # Tags may sit among the fields. They belong to the description, so they are
        # set aside here and put back afterwards.
        if match := _LAST_TAG.search(body):
            trailing_tags.insert(0, match[1])
            body = body[: match.start()].strip()
            matched = True
    return found, " ".join([body, *trailing_tags] if body else trailing_tags)


# --- Document structure -------------------------------------------------------------


@dataclass
class _Found:
    """A task line and its surroundings."""

    line: int
    raw: str
    heading: str | None
    parent_line: int | None
    content_column: int
    notes: list[str] = field(default_factory=list)


@dataclass
class _Item:
    """An open list item. `task` is the closest task at or above it."""

    content_column: int
    task: _Found | None


@dataclass
class _Fence:
    """An open code fence, and the container whose end would also close it."""

    marker: str
    depth: int
    column: int


def _scan(text: str) -> Iterator[_Found]:
    """Yield the task lines, skipping front matter and code.

    Each is yielded once the document has been read, when its notes are complete.
    """
    # Not splitlines(), which also breaks on characters that Obsidian does not, and
    # would put the line numbers out.
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    tasks: list[_Found] = []
    # Open list items at each block-quote depth, outermost first.
    stacks: list[list[_Item]] = [[]]
    fence: _Fence | None = None
    heading: str | None = None
    after_blank = True

    skip = _front_matter_length(lines)
    for number, raw in enumerate(lines[skip:], skip + 1):
        depth, column, content = _measure(raw)
        while len(stacks) <= depth:
            stacks.append([])
        del stacks[depth + 1 :]
        stack = stacks[depth]

        if not content:
            after_blank = True
            # A blank line inside a quote's fence keeps it open; leaving the quote does not.
            if fence and depth < fence.depth:
                fence = None
            continue

        if fence:
            if depth < fence.depth or column < fence.column:
                fence = None
            else:
                _add_note(stack, column, content)
                if content.startswith(fence.marker) and not content.strip(fence.marker[0]):
                    fence = None
                continue

        item = _LIST_ITEM.match(content)
        top_level_heading = _HEADING.match(content) if column < 4 else None
        # Without a blank line before it, unindented text continues the item above.
        if item or top_level_heading or after_blank or _FENCE.match(content):
            while stack and column < stack[-1].content_column:
                stack.pop()
        after_blank = False

        if not stack and column >= 4:
            continue  # An indented code block, or the continuation of a paragraph.

        if opening := _FENCE.match(content):
            _add_note(stack, column, content)
            owner = stack[-1].content_column if stack else 0
            fence = _Fence(opening[1], depth, owner)
        elif item:
            enclosing = stack[-1].task if stack else None
            content_column = column + _content_offset(content, item.end())
            if _TASK.match(content):
                task = _Found(
                    number, raw, heading, enclosing.line if enclosing else None, content_column
                )
                tasks.append(task)
                stack.append(_Item(content_column, task))
            else:
                _add_note(stack, column, content)
                stack.append(_Item(content_column, enclosing))
        elif top_level_heading and not stack:
            heading = top_level_heading[1]
        else:
            _add_note(stack, column, content)

    yield from tasks


def _add_note(stack: list[_Item], column: int, content: str) -> None:
    """Attach a line to the task that the innermost open item belongs to."""
    if stack and (task := stack[-1].task):
        task.notes.append(" " * (column - task.content_column) + content)


def _measure(raw: str) -> tuple[int, int, str]:
    """Split a line into block-quote depth, indentation in columns, and content."""
    depth = 0
    if quote := _QUOTE.match(raw):
        depth = quote[0].count(">")
        raw = raw[quote.end() :]
    content = raw.strip()
    indent = raw[: len(raw) - len(raw.lstrip())]
    return depth, len(indent.expandtabs(4)), content


def _content_offset(content: str, marker_length: int) -> int:
    """Columns from a list marker to its text, which is where nested items align."""
    padding = len(content) - marker_length - len(content[marker_length:].lstrip())
    # Five or more spaces mean the item starts with an indented code block.
    return marker_length + (padding if 1 <= padding <= 4 else 1)


def _front_matter_length(lines: list[str]) -> int:
    """Number of lines taken up by YAML front matter, or 0 if there is none."""
    if lines[0].rstrip() != "---":
        return 0
    for index, line in enumerate(lines[1:], 2):
        if line.rstrip() == "---":
            return index
    return 0
