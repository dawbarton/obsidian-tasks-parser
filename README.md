# obsidian-tasks-parser

Read tasks written for the [Obsidian Tasks](https://github.com/obsidian-tasks-group/obsidian-tasks) plugin from Python. It has no dependencies, does not need Obsidian, and never writes to your notes.

```sh
uv add git+https://github.com/dawbarton/obsidian-tasks-parser
```

## Use

```python
from obsidian_tasks import Priority, parse_vault

tasks = parse_vault("~/notes", glob="tasks*.md")  # list[Task]; glob defaults to "*.md"

overdue = sorted((t for t in tasks if t.is_overdue()), key=lambda t: t.due)
work = [t for t in tasks if t.is_open and t.has_tag("task/work")]
urgent = [t for t in tasks if t.is_open and t.priority <= Priority.HIGH]
broken = [t for t in tasks if t.problems]

for t in overdue:
    print(f"{t.due}  {t.description}  ({t.path.name}:{t.line})")
```

`parse_file(path)`, `parse_text(text)`, and `parse_line(line)` do the same for smaller pieces.

## The `Task` record

| Group | Fields |
| --- | --- |
| Content | `description` (tags kept), `tags`, `priority` |
| Status | `status`, `status_symbol` |
| Dates | `due`, `scheduled`, `start`, `created`, `done`, `cancelled` |
| Other metadata | `recurrence`, `id`, `depends_on`, `on_completion`, `block_link` |
| Location | `path`, `line`, `heading`, `raw` |
| Nesting | `notes`, `parent_line` |
| Diagnostics | `problems` |

It also has `is_open`, `is_overdue(today)`, `has_tag(tag)`, `urgency(today)`, and `to_dict()`, where `today` is optional. Details are in the docstrings in [`model.py`](src/obsidian_tasks/model.py).

## Check `problems`

The plugin reads metadata from the end of the line and stops at the first thing it does not recognise. In `- [ ] Report 📅 2026-01-31 !!`, it sees no due date. This library deliberately gives the same answer, and records the hidden field in `problems`, along with impossible dates, repeated fields, and unknown statuses. An emoji used decoratively in a description is reported too.

## Limitations

- Only the emoji format is read, not the Dataview format (`[due:: 2026-01-31]`).
- Plugin settings are not read. Statuses other than `[ ]`, `[/]`, `[x]`, and `[-]` count as to-do, and there is no global filter or date taken from the filename.
- Recurrence rules are returned as text, without validation or calculation of the next date.
- List nesting follows CommonMark through a small line scanner rather than a full Markdown parser. Underlined (setext) headings are not recognised, and tasks inside `%%` or HTML comments are returned.

## Development

```sh
uv run pytest
uvx ruff check && uvx ruff format --check
```

The parsing rules and some test cases are adapted from the Obsidian Tasks plugin (MIT licence, © 2021 Clare Macrae, Ilyas Landikov and Martin Schenck).
