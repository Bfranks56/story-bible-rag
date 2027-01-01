import hashlib
from pathlib import Path

import pytest

from src.sections import parse_sections
from src.sources import discover


MICRO = Path(__file__).parent / "fixtures" / "micro"


def assert_ranges(data, document):
    lines = data.decode("utf-8").splitlines(keepends=True)
    for section in document.sections:
        assert section.body == "".join(lines[section.start_line - 1:section.end_line])
        assert section.document_sha256 == hashlib.sha256(data).hexdigest()


def test_running_fixture_is_repeatable_and_read_only():
    paths = sorted(MICRO.rglob("*.md"))
    originals = {path: path.read_bytes() for path in paths}
    for path, data in originals.items():
        relative = path.relative_to(MICRO).as_posix()
        document = parse_sections(relative, data)
        assert document == parse_sections(relative, path.read_bytes())
        assert all(section.path == relative for section in document.sections)
        assert_ranges(data, document)
    assert {path: path.read_bytes() for path in paths} == originals

    ves = parse_sections("characters/ves.md", originals[MICRO / "characters/ves.md"])
    assert ves.metadata == {"title": "Ves"}
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in ves.sections] == [
        (("Ves", "Signal"), 6, 6, "Ves uses two short flashes to request extraction.\n"),
    ]
    for relative, heading, body in [
        ("world/kite.md", ("Kite", "Origin"), "Ivo designed the Kite relay.\n"),
        ("story/pier.md", ("Pier", "Event"), "At the pier the crew sees two short flashes.\n"),
        ("characters/archive/ves_LOCKED.md", ("Ves", "Signal"), "Ves uses three long flashes.\n"),
    ]:
        doc = parse_sections(relative, originals[MICRO / relative])
        assert [(s.headings, s.body) for s in doc.sections] == [(heading, body)]
    assert "characters/archive/ves_LOCKED.md" not in discover(MICRO).paths
    assert "characters/drafts/ves.md" not in discover(MICRO).paths
    assert "characters/exercises/ves.md" not in discover(MICRO).paths


def test_ancestry_repeated_headings_crlf_unicode_fences_and_preamble():
    text = (
        "---\r\ntitle: Étoile\r\n---\r\nPreamble.\r\n"
        "# Première\r\n## Signal\r\nFirst.\r\n"
        "```markdown\r\n# Not a heading\r\n```\r\n"
        "#### Detail\r\nDétail.\r\n"
        "# Second\r\n## Signal\r\nSecond.\r\n"
        "## Signal\r\nAgain.\r\n"
    )
    data = text.encode("utf-8")
    doc = parse_sections("characters/etoile.md", data)
    assert doc.metadata == {"title": "Étoile"}
    assert not doc.diagnostics
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in doc.sections] == [
        ((), 4, 4, "Preamble.\r\n"),
        (("Première", "Signal"), 7, 10, "First.\r\n```markdown\r\n# Not a heading\r\n```\r\n"),
        (("Première", "Signal", "Detail"), 12, 12, "Détail.\r\n"),
        (("Second", "Signal"), 15, 15, "Second.\r\n"),
        (("Second", "Signal"), 17, 17, "Again.\r\n"),
    ]
    assert_ranges(data, doc)


def test_headerless_note_and_prose_status_not_inferred():
    data = b"Status: LOCKED\nA note without headings."
    doc = parse_sections("story/note.md", data)
    assert doc.metadata == {}
    assert [d.code for d in doc.diagnostics] == ["missing_front_matter"]
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in doc.sections] == [
        ((), 1, 2, data.decode()),
    ]
    assert_ranges(data, doc)


def test_bom_front_matter_recognizes_metadata_and_preserves_ranges():
    data = (
        b"\xef\xbb\xbf---\r\ntitle: Ves\r\nstatus: LOCKED\r\n"
        b"continuity: example.main\r\n---\r\n# Ves\r\n## Signal\r\n"
        b"Two flashes.\r\n"
    )
    doc = parse_sections("characters/ves.md", data)
    assert doc.metadata == {"title": "Ves", "status": "LOCKED", "continuity": "example.main"}
    assert not doc.diagnostics
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in doc.sections] == [
        (("Ves", "Signal"), 8, 8, "Two flashes.\r\n"),
    ]
    assert_ranges(data, doc)


def test_bom_headerless_heading_and_preamble_preserve_original_slices():
    data = b"\xef\xbb\xbf# Ves\n## Signal\nTwo flashes.\n"
    doc = parse_sections("characters/ves.md", data)
    assert doc.metadata == {}
    assert [d.code for d in doc.diagnostics] == ["missing_front_matter"]
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in doc.sections] == [
        (("Ves", "Signal"), 3, 3, "Two flashes.\n"),
    ]
    assert_ranges(data, doc)

    data = b"\xef\xbb\xbfPreamble.\n# Ves\nBody.\n"
    doc = parse_sections("characters/ves.md", data)
    assert [(s.headings, s.start_line, s.end_line, s.body) for s in doc.sections] == [
        ((), 1, 1, "\ufeffPreamble.\n"),
        (("Ves",), 3, 3, "Body.\n"),
    ]
    assert_ranges(data, doc)


def test_bom_malformed_metadata_keeps_original_document():
    data = b"\xef\xbb\xbf---\ntitle: [bad\n---\n# Heading\nBody\n"
    doc = parse_sections("story/broken.md", data)
    assert [d.code for d in doc.diagnostics] == ["invalid_yaml"]
    assert [(s.start_line, s.end_line, s.body) for s in doc.sections] == [(1, 5, data.decode())]
    assert_ranges(data, doc)


@pytest.mark.parametrize("data,code", [
    (b"---\ntitle: [bad\n---\n# Heading\nBody\n", "invalid_yaml"),
    (b"---\ntitle: one\ntitle: two\n---\nBody\n", "duplicate_key"),
    (b"---\ntitle: unfinished\nBody\n", "unterminated_front_matter"),
])
def test_malformed_metadata_is_visible_and_reviewable(data, code):
    doc = parse_sections("story/broken.md", data)
    assert [d.code for d in doc.diagnostics] == [code]
    assert [(s.headings, s.body) for s in doc.sections] == [((), data.decode())]
    assert_ranges(data, doc)


def test_comments_and_fenced_code_do_not_create_sections():
    data = (b"# Heading\n<!--\n## Hidden\n-->\n~~~\n## Code\n~~~\n"
            b"Visible.\n## Empty\n### Child\nChild body.\n")
    doc = parse_sections("story/comments.md", data)
    assert [(s.headings, s.body) for s in doc.sections] == [
        (("Heading",), "<!--\n## Hidden\n-->\n~~~\n## Code\n~~~\nVisible.\n"),
        (("Heading", "Empty", "Child"), "Child body.\n"),
    ]
    assert_ranges(data, doc)


@pytest.mark.parametrize("path", ["", "/absolute.md", "../outside.md", "a/../b.md", "a//b.md", "./a.md"])
def test_rejects_non_relative_or_noncanonical_paths(path):
    with pytest.raises(ValueError, match="root-relative"):
        parse_sections(path, b"text")


def test_invalid_utf8_is_not_replaced():
    with pytest.raises(UnicodeDecodeError):
        parse_sections("story/note.md", b"\xff")
