from pathlib import Path
import re

import pytest

from src.bible_format import KINDS, Diagnostic, read_metadata, validate_metadata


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


def review_supplement(supplement, parents):
    """Model the documented manual review; P1A.2 does not resolve references."""
    parent = parents.get(supplement["parent_document_id"])
    if parent is None:
        return (Diagnostic("unknown_parent", "parent_document_id", "Resolve the parent for review."),)
    if supplement["snapshot"] != parent["snapshot"]:
        return (Diagnostic("snapshot_mismatch", "snapshot", "Resolve the snapshot difference."),)
    return ()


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
    ("parent_id", "parent_snapshot", "expected"),
    [
        ("world.example", "snapshot.example", None),
        ("world.unknown", "snapshot.example", "unknown_parent"),
        ("world.example", "snapshot.other", "snapshot_mismatch"),
    ],
)
def test_supplement_manual_review_reports_parent_and_snapshot_findings(
    parent_id, parent_snapshot, expected,
):
    supplement = read_metadata(instantiate("supplement.md", "supplement")).metadata
    supplement["parent_document_id"] = parent_id
    parent = read_metadata(instantiate("world-institution.md", "world")).metadata
    parent["snapshot"] = parent_snapshot
    assert not validate_metadata(supplement)
    assert not validate_metadata(parent)
    findings = review_supplement(supplement, {parent["document_id"]: parent})
    assert [finding.code for finding in findings] == ([expected] if expected else [])
    assert all(finding.location and finding.remedy for finding in findings)
