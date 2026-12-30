"""Metadata on a single line. Cases marked "plugin" are adapted from the test suite of
https://github.com/obsidian-tasks-group/obsidian-tasks (MIT licence)."""

import json
from datetime import date, timedelta

import pytest

from obsidian_tasks import Priority, Status, parse_line

DAY = date(2021, 6, 20)


@pytest.mark.parametrize(
    ("symbol", "name"),
    [
        ("🛫", "start"),
        ("➕", "created"),
        ("⏳", "scheduled"),
        ("⌛", "scheduled"),
        ("⏳\ufe0f", "scheduled"),
        ("📅", "due"),
        ("📆", "due"),
        ("🗓", "due"),
        ("🗓\ufe0f", "due"),
        ("✅", "done"),
        ("❌", "cancelled"),
    ],
)
def test_dates(symbol, name):  # plugin
    task = parse_line(f"- [ ] thing {symbol} 2021-06-20")
    assert getattr(task, name) == DAY
    assert task.description == "thing"
    assert task.problems == ()


@pytest.mark.parametrize(
    ("symbol", "priority"),
    [
        ("🔺", Priority.HIGHEST),
        ("⏫", Priority.HIGH),
        ("⏫\ufe0f", Priority.HIGH),
        ("🔼", Priority.MEDIUM),
        ("", Priority.NONE),
        ("🔽", Priority.LOW),
        ("⏬", Priority.LOWEST),
    ],
)
def test_priorities(symbol, priority):  # plugin
    assert parse_line(f"- [ ] thing {symbol}").priority is priority


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("⛔ F12345", ("F12345",)),
        ("⛔\ufe0f F12345", ("F12345",)),
        ("⛔ 123456,abC123", ("123456", "abC123")),
        ("⛔ ab , CD ,  EF  ,    GK", ("ab", "CD", "EF", "GK")),
    ],
)
def test_depends_on(text, expected):  # plugin
    assert parse_line(f"- [ ] thing {text}").depends_on == expected


@pytest.mark.parametrize("task_id", ["pqrd0f", "Abcd0f", "Abcd0f-", "Ab_cd0f"])
def test_id(task_id):  # plugin
    assert parse_line(f"- [ ] thing 🆔 {task_id}").id == task_id


def test_malformed_id_stays_in_description():  # plugin
    task = parse_line("- [ ] 🆔 A*bcd0f")
    assert task.id is None
    assert task.description == "🆔 A*bcd0f"
    assert task.problems == ("not read as metadata: 🆔",)


@pytest.mark.parametrize(
    ("line", "description", "tags"),
    [
        (
            "- [x] a done task #tagone 🗓 2021-09-12 #another-tag ✅ 2021-06-20 #and_another",
            "a done task #tagone #another-tag #and_another",
            ("#tagone", "#another-tag", "#and_another"),
        ),
        ("- [ ] #hello #world #task", "#hello #world #task", ("#hello", "#world", "#task")),
        ("- [ ] a #tag/with/depth 🗓 2021-09-12", "a #tag/with/depth", ("#tag/with/depth",)),
        (
            "* [ ] Export [feeds](https://example.com/#opml) #a/b 🔁 every 4 weeks on Sunday"
            " ⏳ 2022-05-15 #a/c",
            "Export [feeds](https://example.com/#opml) #a/b #a/c",
            ("#a/b", "#a/c"),
        ),
        ("> - [ ] In a callout #tagone", "In a callout #tagone", ("#tagone",)),
        (">>> * [ ] Nested callout #tagone", "Nested callout #tagone", ("#tagone",)),
        ("- [ ] count the # of tomatoes #garden", "count the # of tomatoes #garden", ("#garden",)),
    ],
)
def test_tags(line, description, tags):  # plugin
    task = parse_line(line)
    assert (task.description, task.tags) == (description, tags)


def test_block_link_and_trailing_space():  # plugin
    task = parse_line("- [x] this is a ✅ done task 🗓 2021-09-12 ✅ 2021-06-20 ^my-precious  ")
    assert task.block_link == "^my-precious"
    assert task.due == date(2021, 9, 12)
    assert task.done == DAY
    assert task.description == "this is a ✅ done task"


@pytest.mark.parametrize(
    ("symbol", "status", "is_open"),
    [
        (" ", Status.TODO, True),
        ("/", Status.IN_PROGRESS, True),
        ("x", Status.DONE, False),
        ("-", Status.CANCELLED, False),
    ],
)
def test_status(symbol, status, is_open):
    task = parse_line(f"- [{symbol}] thing")
    assert (task.status, task.status_symbol, task.is_open) == (status, symbol, is_open)
    assert task.problems == ()


def test_unknown_status_is_open_and_reported():
    task = parse_line("- [?] thing")
    assert task.status is Status.TODO
    assert task.problems == ("unknown status treated as to-do: [?]",)


@pytest.mark.parametrize(
    "line",
    ["", "text", "- bullet", "[ ] no bullet", "-[ ] no space", "- [] empty", "- [a](url)",
     "- [[link]]", "# [ ] heading"],
)  # fmt: skip
def test_not_tasks(line):
    assert parse_line(line) is None


def test_all_fields_together():
    task = parse_line(
        "1. [ ] thing ⏫ 🔁 every 2 weeks when done 🏁 Delete 🆔 a1 ⛔ b2,c3"
        " ➕ 2021-01-01 🛫 2021-01-02 ⏳ 2021-01-03 📅 2021-01-04\r\n"
    )
    assert task.description == "thing"
    assert task.priority is Priority.HIGH
    assert task.recurrence == "every 2 weeks when done"
    assert task.on_completion == "delete"
    assert (task.id, task.depends_on) == ("a1", ("b2", "c3"))
    assert task.created == date(2021, 1, 1)
    assert task.start == date(2021, 1, 2)
    assert task.scheduled == date(2021, 1, 3)
    assert task.due == date(2021, 1, 4)
    assert task.problems == ()
    json.dumps(task.to_dict())


def test_unrecognised_text_hides_earlier_fields():
    task = parse_line("- [ ] thing 📅 2021-06-20 ❗")
    assert task.due is None
    assert task.description == "thing 📅 2021-06-20 ❗"
    assert task.problems == ("not read as metadata: 📅",)


def test_impossible_date_does_not_hide_other_fields():
    task = parse_line("- [ ] thing ⏫ 📅 2024-11-31")
    assert (task.due, task.priority) == (None, Priority.HIGH)
    assert task.problems == ("invalid due date: 2024-11-31",)


def test_leftmost_of_repeated_fields_wins():
    task = parse_line("- [ ] thing 📅 2021-06-20 📅 2022-01-01")
    assert task.due == DAY
    assert task.problems == ("repeated due: ignored 2022-01-01",)


def test_is_overdue():
    task = parse_line("- [ ] thing 📅 2021-06-20")
    assert not task.is_overdue(DAY)
    assert task.is_overdue(DAY + timedelta(1))
    assert not parse_line("- [x] thing 📅 2021-06-20").is_overdue(DAY + timedelta(1))
    assert not parse_line("- [ ] thing").is_overdue(DAY)


def test_has_tag():
    task = parse_line("- [ ] thing #Task/uob")
    assert task.has_tag("task/uob") and task.has_tag("#task")
    assert not task.has_tag("tas") and not task.has_tag("task/uob/x")


@pytest.mark.parametrize(
    ("symbol", "days", "expected"),
    [
        ("📅", -200, 12.0), ("📅", -7, 12.0), ("📅", 0, 8.8), ("📅", 1, 8.34286),
        ("📅", 6, 6.05714), ("📅", 13, 2.85714), ("📅", 14, 2.4), ("📅", 200, 2.4),
        ("⏳", -20, 5.0), ("⏳", 0, 5.0), ("⏳", 1, 0.0),
        ("🛫", -22, 0.0), ("🛫", 0, 0.0), ("🛫", 1, -3.0),
    ],
)  # fmt: skip
def test_urgency_of_dates(symbol, days, expected):  # plugin
    task = parse_line(f"- [ ] thing 🔽 {symbol} {DAY + timedelta(days)}")
    assert task.urgency(DAY) == pytest.approx(expected, abs=1e-5)


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [("🔺", 9.0), ("⏫", 6.0), ("🔼", 3.9), ("", 1.95), ("🔽", 0.0), ("⏬", -1.8)],
)
def test_urgency_of_priorities(symbol, expected):  # plugin
    assert parse_line(f"- [ ] thing {symbol}").urgency(DAY) == pytest.approx(expected)


# Regressions from an independent review, confirmed against the plugin's parser.
def test_emoji_inside_tag_is_not_metadata():
    task = parse_line("- [ ] #a🆔b")
    assert (task.tags, task.id) == (("#a🆔b",), None)


def test_plugin_pass_limit():
    assert parse_line("- [ ] 📅 2021-06-20" + " #a" * 20).due == DAY
    assert parse_line("- [ ] 📅 2021-06-20" + " #a" * 21).due is None


def test_tab_after_tag():
    task = parse_line("- [ ] #a\t b")
    assert task.tags == ("#a",) and task.has_tag("a")


def test_invalid_repeated_date_is_reported():
    task = parse_line("- [ ] thing 📅 2021-06-20 📅 2025-02-30")
    assert task.due == DAY
    assert task.problems == ("repeated due: ignored 2025-02-30", "invalid due date: 2025-02-30")


@pytest.mark.parametrize("line", ["⛔a" + ",a " * 5000 + "?", "🔁" + " " * 20000 + "?"])
def test_malformed_fields_do_not_backtrack(line):
    # With the plugin's own expressions the first of these would never finish.
    assert parse_line("- [ ] " + line).problems != ()
