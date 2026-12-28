import pytest

from luwak.config import PRIVATE, PUBLIC, Source
from luwak.notes import MAX_CHARS, passages, read_source

SRC = Source("s", PUBLIC, path="/x")


@pytest.mark.parametrize("front", [
    "---\nprivate: true\n---\n", "---\nprivate: yes\n---\n", '---\nprivate: "true"\n---\n', "---\nPrivate: True\n---\n",
    "---\nlocal_only: true\n---\n", "---\nlocal-only: true\n---\n", "\ufeff---\nprivate: true\n---\n", "\n---\nprivate: true\n---\n",
    "---\r\nprivate: true\r\n---\r\n".replace("\r", ""), "---\ntitle: [broken\nprivate: true\n---\n", "---\nprivate: true\nnever closed\n",
    "---\ndate: 2026-02-30\nprivate: true\n---\n",
])
def test_a_note_marked_private_is_never_read(front):
    assert passages(SRC, "a.md", front + "# T\n\nsecret") == []


@pytest.mark.parametrize("front, read", [
    ("---\nprivate: true\n---\n", True), ("---\ntitle: [broken\nprivate: true\n---\n", True), ("---\nprivate: true\nnever closed\n", True),
    ("---\nlocal_only: true\n---\n", False), ("---\nprivate: true\nlocal-only: true\n---\n", False),
    ("---\ntitle: [broken\nprivate: true\nlocal_only: true\n---\n", False), ("---\nprivate: true\nLocal_Only: yes\nnever closed\n", False)])
def test_the_private_half_reads_private_notes_but_not_local_ones(front, read):
    assert bool(passages(Source("v", PRIVATE, path="/x"), "a.md", front + "# T\n\nsecret")) is read


@pytest.mark.parametrize("front", ["", "---\nprivate: false\n---\n", "---\ntitle: x\n---\n", "---\nprivate: no\n---\n", "---\ntitle: [broken\n---\n",
                                   "---\ndate: 2026-02-30\n---\n"])
def test_other_notes_are_read(front):
    assert any("hello" in p.text for p in passages(SRC, "a.md", front + "# T\n\nhello"))


def test_headings_make_a_trail_and_code_is_not_a_heading():
    got = passages(SRC, "a.md", "# A\n\none\n\n## B\n\n```\n# not a heading\n```\n\n# C\n\nthree")
    assert [p.heading for p in got] == ["A", "A > B", "C"]


def test_long_text_is_cut_without_losing_any():
    words = [f"w{i}" for i in range(3000)]
    got = passages(SRC, "a.md", "# A\n\n" + "\n".join(words))
    assert all(len(p.text) <= MAX_CHARS for p in got)
    assert " ".join(p.text for p in got).split() == words


def test_links_out_of_the_folder_and_excluded_files_are_skipped(tmp_path):
    root, out = tmp_path / "root", tmp_path / "out"
    (root / "old").mkdir(parents=True), out.mkdir()
    (out / "secret.md").write_text("outside")
    (root / "link.md").symlink_to(out / "secret.md")
    (root / "folder").symlink_to(out)
    (root / "old" / "x.md").write_text("excluded")
    (root / "ok.md").write_text("fine")
    assert [p.path for p in read_source(Source("s", PUBLIC, path=str(root), exclude=("old/*",)), root)] == ["ok.md"]
