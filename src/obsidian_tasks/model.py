"""The task record returned by the parser, and the enumerations it uses.

Semantics (what counts as open, how urgency is scored) follow the Obsidian Tasks
plugin, so that a script and the plugin's own queries agree.
"""

from dataclasses import dataclass, fields
from datetime import date
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any


class Priority(IntEnum):
    """Task priority. Smaller is more important, so sorting puts urgent work first.

    As in the plugin, a task with no priority ranks between medium and low.
    """

    HIGHEST = 0
    HIGH = 1
    MEDIUM = 2
    NONE = 3
    LOW = 4
    LOWEST = 5


class Status(Enum):
    """What a checkbox symbol means, under the plugin's default settings."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


_PRIORITY_URGENCY = {
    Priority.HIGHEST: 9.0,
    Priority.HIGH: 6.0,
    Priority.MEDIUM: 3.9,
    Priority.NONE: 1.95,
    Priority.LOW: 0.0,
    Priority.LOWEST: -1.8,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Task:
    """One checkbox line, with its metadata and position.

    A field the plugin could not read is left at its default, and `problems` says why.
    """

    description: str
    """Text with the metadata removed. Tags are kept, as in the plugin."""
    tags: tuple[str, ...] = ()
    """Tags in order of appearance, each with its leading `#`."""
    priority: Priority = Priority.NONE

    status: Status = Status.TODO
    status_symbol: str = " "
    """The character between the brackets, for vaults with custom statuses."""

    due: date | None = None
    scheduled: date | None = None
    start: date | None = None
    created: date | None = None
    done: date | None = None
    cancelled: date | None = None

    recurrence: str | None = None
    """The rule as written, such as `every week when done`. It is not validated."""
    id: str | None = None
    depends_on: tuple[str, ...] = ()
    on_completion: str | None = None
    """`keep` or `delete`."""
    block_link: str | None = None
    """The Obsidian block reference, including its `^`."""

    path: Path | None = None
    line: int = 1
    """Line number, counted from 1."""
    heading: str | None = None
    """Text of the nearest heading above the task."""
    raw: str = ""
    """The source line, unmodified."""

    notes: tuple[str, ...] = ()
    """Non-blank lines nested under the task, with their relative indentation.

    Lines nested under a sub-task belong to that sub-task alone.
    """
    parent_line: int | None = None
    """Line number of the closest enclosing task, if there is one."""

    problems: tuple[str, ...] = ()
    """Descriptions of metadata that is malformed, repeated, or was not read."""

    @property
    def is_open(self) -> bool:
        """Whether the task is neither done nor cancelled."""
        return self.status in (Status.TODO, Status.IN_PROGRESS)

    def is_overdue(self, today: date | None = None) -> bool:
        """Whether the task is open and its due date has passed."""
        return self.is_open and self.due is not None and self.due < (today or date.today())

    def has_tag(self, tag: str) -> bool:
        """Whether the task has `tag` or a sub-tag of it. Case and `#` are ignored."""
        wanted = tag.removeprefix("#").casefold()
        return any(
            t == wanted or t.startswith(wanted + "/")
            for t in (own.removeprefix("#").casefold() for own in self.tags)
        )

    def urgency(self, today: date | None = None) -> float:
        """The plugin's urgency score. Larger is more urgent."""
        today = today or date.today()
        score = _PRIORITY_URGENCY[self.priority]
        if self.due is not None:
            # Ramps from 0.2 a fortnight before the due date to 1.0 a week after it.
            days_overdue = min(max((today - self.due).days, -14), 7)
            score += 12.0 * ((days_overdue + 14) * 0.8 / 21 + 0.2)
        if self.scheduled is not None and today >= self.scheduled:
            score += 5.0
        if self.start is not None and today < self.start:
            score -= 3.0
        return score

    def to_dict(self) -> dict[str, Any]:
        """All fields as JSON-serialisable values."""
        return {f.name: _to_json(getattr(self, f.name)) for f in fields(self)}


def _to_json(value: Any) -> Any:
    if isinstance(value, Priority):
        return value.name.lower()
    if isinstance(value, Status):
        return value.value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return list(value)
    return value
