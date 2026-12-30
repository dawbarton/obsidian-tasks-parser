"""Document structure: position, nesting, notes, code blocks, and vault traversal."""

import pytest

from obsidian_tasks import parse_file, parse_text, parse_vault


def found(text):
    return [(t.line, t.description) for t in parse_text(text)]


def test_position():
    tasks = parse_text("- [ ] a\n\n# One #\n\n- [ ] b\n\n## Two\ntext\n* [ ] c\n", "x.md")
    assert [(t.line, t.heading, t.raw) for t in tasks] == [
        (1, None, "- [ ] a"),
        (5, "One", "- [ ] b"),
        (9, "Two", "* [ ] c"),
    ]
    assert str(tasks[0].path) == "x.md"


def test_notes_and_parents():
    text = """\
- [ ] a
    - note
        - deeper

    paragraph
    - [ ] b
        - about b
    - more on a
- plain
    - [ ] c
- [ ] d
"""
    a, b, c, d = parse_text(text)
    assert a.notes == ("- note", "    - deeper", "paragraph", "- more on a")
    assert b.notes == ("- about b",)
    assert (a.parent_line, b.parent_line, c.parent_line, d.parent_line) == (None, 1, None, None)
    assert c.notes == d.notes == ()


def test_grandparent_through_plain_bullet():
    tasks = parse_text("- [ ] a\n\t- note\n\t\t- [ ] b")
    assert tasks[1].parent_line == 1


@pytest.mark.parametrize("fence", ["```", "~~~", "````"])
def test_fenced_code_is_skipped(fence):
    assert found(f"{fence}md\n- [ ] no\n{fence}\n- [ ] yes") == [(4, "yes")]


def test_shorter_fence_does_not_close():
    assert found("````\n```\n- [ ] no\n````\n- [ ] yes") == [(5, "yes")]


def test_fence_ends_with_its_quote():
    assert found("> ```tasks\n> - [ ] no\n\n- [ ] yes") == [(4, "yes")]
    assert found("> ```\n> x\n> ```\n> - [ ] yes") == [(4, "yes")]


def test_fence_ends_with_its_list_item():
    assert found("- a\n  ```\n  - [ ] no\n- [ ] yes") == [(4, "yes")]


def test_fence_in_task_is_a_note():
    (task,) = parse_text("- [ ] a\n  ```\n  - [ ] no\n  ```\n  - after")
    assert task.notes == ("```", "- [ ] no", "```", "- after")


def test_indented_code_is_skipped():
    assert found("text\n\n    - [ ] no\n\n- [ ] yes") == [(5, "yes")]


def test_list_ends_at_unindented_paragraph():
    first, second = parse_text("- [ ] a\n\ntext\n\n  - [ ] b")
    assert first.notes == ()
    assert second.parent_line is None


def test_front_matter_is_skipped():
    tasks = parse_text("---\n# comment\nx:\n  - [ ] no\n---\n- [ ] yes")
    assert [(t.line, t.heading, t.description) for t in tasks] == [(6, None, "yes")]


def test_unclosed_front_matter_is_text():
    assert found("---\n- [ ] yes") == [(2, "yes")]


def test_line_numbers_survive_unusual_line_breaks():
    assert found("a\u2028b\x0cc\r\n- [ ] yes\r\n") == [(2, "yes")]


def test_empty():
    assert parse_text("") == []


def test_parse_vault(tmp_path):
    for name in ("tasks.md", "b/tasks-b.md", "b/other.md", ".trash/tasks.md", "tasks.txt"):
        file = tmp_path / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(f"- [ ] {name}", encoding="utf-8")
    names = [t.description for t in parse_vault(tmp_path, glob="tasks*.md")]
    assert names == ["b/tasks-b.md", "tasks.md"]
    assert len(parse_vault(tmp_path)) == 3


def test_missing_vault_raises(tmp_path):
    with pytest.raises(NotADirectoryError):
        parse_vault(tmp_path / "missing")


def test_parse_file_with_bom_and_bad_bytes(tmp_path):
    file = tmp_path / "a.md"
    file.write_bytes(b"\xef\xbb\xbf- [ ] first\n- [ ] bad \xff\n")
    assert [t.description for t in parse_file(file)] == ["first", "bad \ufffd"]
