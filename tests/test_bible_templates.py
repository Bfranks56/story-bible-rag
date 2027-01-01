from pathlib import Path
import re

import pytest

from src.bible_format import KINDS, read_metadata, validate_metadata, validate_supplement_parent


TEMPLATES = Path("docs/bible-templates")
TYPES = {
    "character.md": {
        "kinds": ("character",),
        "sections": ("Identity", "Motivation", "Voice", "Behavior", "Arc", "Knowledge limits"),
    },
    "world-institution.md": {
        "kinds": ("world", "institution"),
        "sections": ("Governance", "Rules", "Constraints", "Exceptions"),
    },
    "technology-mobile-suit.md": {
        "kinds": ("technology", "mobile_suit"),
        "sections": ("Design", "Capabilities", "Limitations", "Dependencies"),
    },
    "relationship-dynamic.md": {
        "kinds": ("relationship", "dynamic"),
        "sections": ("Participants", "Changes over time", "Disclosure history"),
    },
    "concept.md": {
        "kinds": ("concept",),
        "sections": ("Definition", "Scope", "Boundaries", "Linked examples"),
    },
    "story-arc.md": {
        "kinds": ("story", "arc"),
        "sections": ("Ordered events", "Participants", "Consequences", "Unresolved beats"),
    },
    "supplement.md": {
        "kinds": ("supplement",),
        "sections": ("Scope", "Referenced sections"),
    },
}


def instantiate(filename, kind):
    text = (TEMPLATES / filename).read_text(encoding="utf-8")
    default_kind = TYPES[filename]["kinds"][0]
    text = text.replace(f"kind: {default_kind}\n", f"kind: {kind}\n")
    for placeholder, value in {
        "<document-id>": f"{kind}.example",
        "<title>": "Synthetic example",
        "<continuity-id>": "continuity.example",
        "<snapshot-id>": "snapshot.example",
        "<document-version>": "1.0",
        "<parent-document-id>": "world.example",
    }.items():
        text = text.replace(placeholder, value)
    text = re.sub(
        r"(^## .+? \{#[a-z0-9-]+\}$)",
        r"\1\n\nSynthetic example content.",
        text,
        flags=re.MULTILINE,
    )
    return text


@pytest.mark.parametrize(
    ("filename", "kind"),
    [(filename, kind) for filename, spec in TYPES.items() for kind in spec["kinds"]],
)
def test_synthetic_instances_satisfy_metadata_and_body_contract(filename, kind):
    text = instantiate(filename, kind)
    result = read_metadata(text)
    assert not result.diagnostics
    assert not validate_metadata(result.metadata)
    assert result.metadata["kind"] == kind
    assert result.metadata["status"] == "DRAFT"
    assert "<" not in text and ">" not in text
    assert re.findall(r"^# (.+)$", result.body, re.MULTILINE) == [result.metadata["title"]]
    headings = re.findall(r"^## (.+?) \{#([a-z0-9-]+)\}$", result.body, re.MULTILINE)
    expected = (*TYPES[filename]["sections"], "Revision notes")
    assert headings == [(name, name.lower().replace(" ", "-")) for name in expected]


def test_every_template_starts_as_draft_without_approval_claims():
    assert {path.name for path in TEMPLATES.glob("*.md")} == set(TYPES)
    assert {kind for spec in TYPES.values() for kind in spec["kinds"]} == KINDS
    for path in TEMPLATES.glob("*.md"):
        result = read_metadata(path.read_text(encoding="utf-8"))
        assert not result.diagnostics
        assert result.metadata["status"] == "DRAFT"
        assert "section_statuses" not in result.metadata
        assert not (set(result.metadata) - {
            "schema_version", "document_id", "title", "kind", "continuity",
            "snapshot", "version", "status", "parent_document_id",
        })


@pytest.mark.parametrize(
    ("parent_id", "parent_snapshot", "parent_continuity", "expected"),
    [
        ("world.example", "snapshot.example", "continuity.example", []),
        (None, "snapshot.example", "continuity.example", ["unknown_parent"]),
        ("world.other", "snapshot.example", "continuity.example", ["unknown_parent"]),
        ("world.example", "snapshot.other", "continuity.example", ["snapshot_mismatch"]),
        ("world.example", "snapshot.example", "continuity.other", ["continuity_mismatch"]),
        ("world.example", "snapshot.other", "continuity.other", ["snapshot_mismatch", "continuity_mismatch"]),
    ],
)
def test_supplement_parent_review_findings(
    parent_id, parent_snapshot, parent_continuity, expected,
):
    supplement = read_metadata(instantiate("supplement.md", "supplement")).metadata
    assert not validate_metadata(supplement)
    parent = None
    if parent_id is not None:
        parent = read_metadata(instantiate("world-institution.md", "world")).metadata
        parent.update(document_id=parent_id, snapshot=parent_snapshot, continuity=parent_continuity)
        assert not validate_metadata(parent)
    findings = validate_supplement_parent(supplement, parent)
    assert [finding.code for finding in findings] == expected
    assert all(finding.location and finding.remedy for finding in findings)


def test_supplement_parent_review_rejects_invalid_metadata():
    supplement = read_metadata(instantiate("supplement.md", "supplement")).metadata
    parent = read_metadata(instantiate("world-institution.md", "world")).metadata
    del parent["snapshot"]
    with pytest.raises(ValueError, match="Invalid parent metadata: missing_field at snapshot"):
        validate_supplement_parent(supplement, parent)
    del supplement["parent_document_id"]
    with pytest.raises(ValueError, match="Invalid supplement metadata: missing_field at parent_document_id"):
        validate_supplement_parent(supplement, None)
