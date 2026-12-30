# obsidian-tasks-parser

> [!IMPORTANT]
> **This library is AI-generated.** The code, tests, and documentation were written by Claude (Anthropic) using Claude Code, to a design agreed with David A. W. Barton. Its reading of task metadata was compared with the plugin's own parser on about 6,900 real task lines, with no differences found. List nesting and code blocks were compared with the CommonMark reference implementation on random documents, but not with Obsidian itself. The code was also reviewed for bugs by a second AI, OpenAI's Codex.

A small Python library that finds tasks written for the [Obsidian Tasks](https://github.com/obsidian-tasks-group/obsidian-tasks) plugin and returns them, with their metadata, as a list. It is meant for scripts that summarise tasks, find overdue ones, or export them. It has no dependencies, does not need Obsidian, and never writes to your notes.

## Install

Requires Python 3.11 or later.

```sh
uv add git+https://github.com/dawbarton/obsidian-tasks-parser
```

## Use

```python
import json
from collections import Counter
from obsidian_tasks import Priority, parse_vault

tasks = parse_vault("~/notes", glob="tasks*.md")

# Overdue tasks, oldest first
for t in sorted((t for t in tasks if t.is_overdue()), key=lambda t: t.due):
    print(f"{t.due}  {t.description}  ({t.path.name}:{t.line})")

# Important open tasks with a given tag
urgent = [t for t in tasks if t.is_open and t.priority <= Priority.HIGH and t.has_tag("task/work")]

# Open tasks per tag
print(Counter(tag for t in tasks if t.is_open for tag in t.tags))

# Export as JSON
print(json.dumps([t.to_dict() for t in tasks], ensure_ascii=False, indent=2))
```

## API

| Function | Returns |
| --- | --- |
| `parse_vault(root, glob="*.md")` | Tasks from every matching file under `root`, skipping hidden folders |
| `parse_file(path)` | Tasks from one file |
| `parse_text(text, path=None)` | Tasks from a string |
| `parse_line(line)` | One `Task`, or `None` if the line is not a task |

`Task` is a frozen dataclass:

| Field | Type | Notes |
| --- | --- | --- |
| `description` | `str` | Metadata removed, tags kept |
| `tags` | `tuple[str, ...]` | Each with its leading `#` |
| `priority` | `Priority` | `HIGHEST` (0) to `LOWEST` (5); `NONE` ranks between `MEDIUM` and `LOW` |
| `status` | `Status` | `TODO`, `IN_PROGRESS`, `DONE`, or `CANCELLED` |
| `status_symbol` | `str` | The character between the brackets |
| `due`, `scheduled`, `start`, `created`, `done`, `cancelled` | `date \| None` | |
| `recurrence` | `str \| None` | Rule as written, such as `every week when done` |
| `id`, `block_link` | `str \| None` | |
| `depends_on` | `tuple[str, ...]` | IDs of other tasks |
| `on_completion` | `str \| None` | `keep` or `delete` |
| `path`, `line`, `heading`, `raw` | | File, line number from 1, nearest heading above, and source line |
| `notes` | `tuple[str, ...]` | Lines nested under the task |
| `parent_line` | `int \| None` | Line number of the enclosing task |
| `problems` | `tuple[str, ...]` | Metadata that could not be read; see below |

| Member | Meaning |
| --- | --- |
| `is_open` | Property: neither done nor cancelled |
| `is_overdue(today=None)` | Open, with a due date before `today` |
| `has_tag(tag)` | Has the tag or a sub-tag of it, ignoring case |
| `urgency(today=None)` | The plugin's urgency score; larger is more urgent |
| `to_dict()` | All fields as JSON-serialisable values |

## Check `problems`

The plugin reads metadata from the end of the line and stops at the first thing it does not recognise. In `- [ ] Report 📅 2026-01-31 !!`, it sees no due date. This library deliberately gives the same answer, and records the hidden field in `problems`, along with impossible dates, repeated fields, and unknown statuses. An emoji used decoratively in a description is reported too.

## Limitations

- Only the emoji format is read, not the Dataview format (`[due:: 2026-01-31]`).
- Plugin settings are not read. Statuses other than `[ ]`, `[/]`, `[x]`, and `[-]` count as to-do, and there is no global filter or date taken from the filename.
- Recurrence rules are returned as text, without validation or calculation of the next date.
- Document structure follows CommonMark, and Obsidian may differ in unusual cases. As in CommonMark, checkboxes inside code or HTML blocks are not tasks. Those inside Obsidian's `%%` comments are returned.

## Development

```sh
uv run pytest
uvx ruff check && uvx ruff format --check
```

The parsing rules and some test cases are adapted from the Obsidian Tasks plugin (MIT licence, © 2021 Clare Macrae, Ilyas Landikov and Martin Schenck).
