from pathlib import Path

import pytest
import yaml

from src.bible_format import read_metadata, validate_metadata


EXAMPLE = """\
---
schema_version: "1"
document_id: character.aster
title: Aster
kind: character
continuity: example.main
snapshot: release.2026
version: "2.0"
status: DRAFT
links:
  - world.garden
aliases:
  - id: alias.stargazer
    name: Stargazer
section_statuses:
  knowledge-limits: OPEN
---
# Aster

Example.
"""


def codes(diagnostics):
    return {item.code for item in diagnostics}


def test_round_trip_preserves_body_and_distinct_version_and_snapshot():
    result = read_metadata(EXAMPLE)
    assert not result.diagnostics
    assert not validate_metadata(result.metadata)
    assert result.metadata["version"] == "2.0"
    assert result.metadata["snapshot"] == "release.2026"
    reconstructed = "---\n" + yaml.safe_dump(result.metadata, sort_keys=False) + "---\n" + result.body
    reread = read_metadata(reconstructed)
    assert reread.metadata == result.metadata
    assert reread.body == result.body
    assert not reread.diagnostics
    assert not validate_metadata(reread.metadata)


def test_documented_example_passes_metadata_validation():
    documentation = Path("docs/BIBLE_FORMAT.md").read_text(encoding="utf-8")
    example = documentation.split("```markdown\n", 1)[1].split("```", 1)[0]
    result = read_metadata(example)
    assert not result.diagnostics
    assert not validate_metadata(result.metadata)


@pytest.mark.parametrize("status", ["DRAFT", "OPEN", "ELEVATED", "LOCKED", "SUPERSEDED", "REJECTED"])
def test_every_status_is_valid_for_document_and_section(status):
    result = read_metadata(EXAMPLE)
    result.metadata["status"] = status
    result.metadata["section_statuses"]["knowledge-limits"] = status
    assert not validate_metadata(result.metadata)


def test_legacy_title_only_is_readable_without_inventing_fields():
    result = read_metadata("---\ntitle: Old title\nlegacy_field: retain me\n---\n# Old title\n")
    assert result.metadata == {"title": "Old title", "legacy_field": "retain me"}
    assert result.body == "# Old title\n"
    assert not result.diagnostics
    diagnostics = validate_metadata(result.metadata)
    assert {item.location for item in diagnostics if item.code == "missing_field"} == {
        "schema_version", "document_id", "kind", "continuity", "snapshot", "version", "status",
    }
    assert any(item.code == "unknown_field" and item.location == "legacy_field" for item in diagnostics)
    assert all(item.remedy for item in diagnostics)


@pytest.mark.parametrize(
    ("text", "code", "location"),
    [
        ("---\ntitle: A\ntitle: B\n---\n# A\n", "duplicate_key", "line 3"),
        ("---\nsection_statuses:\n  identity: DRAFT\n  identity: LOCKED\n---\n", "duplicate_key", "line 4"),
        ("---\nstatus: [\n---\nbody", "invalid_yaml", "line 3"),
        ("---\n- a\n- b\n---\n", "front_matter_not_mapping", "front matter"),
        ("---\ntrue: value\n---\n", "invalid_yaml", "line 2"),
        ("---\nfirst: &x DRAFT\nstatus: *x\n---\n", "yaml_alias", "line 3"),
        ("---\n<<: {status: LOCKED}\n---\n", "invalid_yaml", "line 2"),
    ],
)
def test_ambiguous_or_unsafe_yaml_is_rejected(text, code, location):
    result = read_metadata(text)
    assert result.metadata == {}
    assert result.diagnostics[0].code == code
    assert result.diagnostics[0].location == location
    assert result.diagnostics[0].remedy


def test_missing_or_unclosed_front_matter_preserves_original_body():
    for text, code in [("# Legacy_LOCKED\n", "missing_front_matter"), ("---\ntitle: Incomplete\n", "unterminated_front_matter")]:
        result = read_metadata(text)
        assert result.body == text
        assert result.metadata == {}
        assert result.original_text == text
        assert result.diagnostics[0].code == code
        assert "missing_field" in codes(validate_metadata(result.metadata))


@pytest.mark.parametrize(
    "text",
    [
        "---\ntitle: A\nlegacy: !!bool invalid\n---\n# A\n",
        "---\ntitle: A\nlegacy: !!timestamp invalid\n---\n# A\n",
        "---\ntitle: A\nlegacy: !!int \"\"\n---\n# A\n",
        "---\ntitle: A\nlegacy_date: 2026-02-30\n---\n# A\n",
        "---\ntitle: A\nlegacy: !!int invalid\n---\n# A\n",
    ],
)
def test_constructor_failures_are_structured_and_preserve_original_input(text):
    result = read_metadata(text)
    assert result.metadata == {}
    assert result.body == text
    assert result.original_text == text
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].code == "invalid_yaml"
    assert result.diagnostics[0].location.startswith("line ")
    assert result.diagnostics[0].remedy


def test_indented_delimiter_in_block_scalar_is_preserved_and_round_trips():
    text = (
        "---\n"
        "title: A\n"
        "legacy_notes: |\n"
        "  first\n"
        "  ---\n"
        "  last\n"
        "---\n"
        "# A\n"
    )
    result = read_metadata(text)
    assert not result.diagnostics
    assert result.metadata["legacy_notes"] == "first\n---\nlast\n"
    assert result.body == "# A\n"
    assert result.original_text == text

    reconstructed = "---\n" + yaml.safe_dump(result.metadata, sort_keys=False) + "---\n" + result.body
    reread = read_metadata(reconstructed)
    assert not reread.diagnostics
    assert reread.metadata == result.metadata
    assert reread.body == result.body
    assert reread.original_text == reconstructed


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("schema_version", 1, "invalid_field"),
        ("schema_version", "2", "invalid_schema_version"),
        ("document_id", "A Name", "invalid_id"),
        ("continuity", "bad/id", "invalid_id"),
        ("snapshot", " release ", "invalid_field"),
        ("version", 2.0, "invalid_field"),
        ("title", " ", "invalid_field"),
        ("kind", "other", "invalid_kind"),
        ("status", "locked", "invalid_status"),
        ("status", ["LOCKED"], "invalid_field"),
        ("links", ["world.valid", "world.valid"], "duplicate_id"),
        ("links", ["World Invalid"], "invalid_id"),
        ("aliases", [{"id": "alias.a", "name": "A"}, {"id": "alias.a", "name": "B"}], "duplicate_id"),
        ("aliases", [{"id": "alias.a"}], "invalid_alias"),
        ("section_statuses", {"identity": "APPROVED"}, "invalid_status"),
        ("section_statuses", {"bad id": "OPEN"}, "invalid_id"),
        ("section_statuses", ["OPEN"], "invalid_section_statuses"),
    ],
)
def test_invalid_declarations_produce_actionable_diagnostics(field, value, code):
    metadata = read_metadata(EXAMPLE).metadata
    metadata[field] = value
    diagnostics = validate_metadata(metadata)
    assert code in codes(diagnostics)
    assert all(item.location and item.remedy for item in diagnostics)


def test_supplement_requires_explicit_parent_and_cannot_parent_itself():
    metadata = read_metadata(EXAMPLE).metadata
    metadata["kind"] = "supplement"
    assert any(d.location == "parent_document_id" and d.code == "missing_field" for d in validate_metadata(metadata))
    metadata["parent_document_id"] = metadata["document_id"]
    assert "invalid_parent" in codes(validate_metadata(metadata))
    metadata["parent_document_id"] = "world.garden"
    assert not validate_metadata(metadata)
    metadata["kind"] = "character"
    assert "invalid_parent" in codes(validate_metadata(metadata))
