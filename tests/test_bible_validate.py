import hashlib
import json
import os
import subprocess
import sys

import pytest

from src import bible_conflicts, bible_migrate, bible_validate


def document(root, name, doc_id, kind, sections, extra=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    headings = "\n".join(f"## {title} {{#{title.lower().replace(' ', '-')}}}\n"
                         for title in (*sections, "Revision notes"))
    path.write_text(
        '---\nschema_version: "1"\n'
        f"document_id: {doc_id}\ntitle: {doc_id}\nkind: {kind}\n"
        'continuity: example.main\nsnapshot: release.1\nversion: "1"\n'
        f"status: DRAFT\n{extra}---\n# {doc_id}\n{headings}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def collection(tmp_path):
    parent = document(tmp_path, "world/parent.md", "world.example", "world",
                      ("Governance", "Rules", "Constraints", "Exceptions"))
    supplement = document(tmp_path, "supplements/extra.md", "supplement.example", "supplement",
                          ("Scope", "Referenced sections"),
                          "parent_document_id: world.example\nlinks: [world.example]\n")
    return tmp_path, parent, supplement


def run(root, mode):
    return subprocess.run([sys.executable, "-m", "src.bible_validate", "--root", str(root),
                           "--mode", mode], text=True, capture_output=True, check=False)


def codes(result):
    return {item["code"] for item in result["issues"]}


def test_strict_valid_collection_is_read_only(collection):
    root, parent, supplement = collection
    before = {p: p.read_bytes() for p in (parent, supplement)}
    result = run(root, "strict")
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["issues"] == []
    assert {p: p.read_bytes() for p in before} == before
    assert not (root / ".story").exists()


@pytest.mark.parametrize(("which", "old", "new", "expected"), [
    ("parent", "## Rules {#rules}\n", "", "missing_section"),
    ("supplement", "snapshot: release.1", "snapshot: release.2", "snapshot_mismatch"),
    ("supplement", "links: [world.example]", "links: [world.missing]", "broken_reference"),
    ("parent", "## Rules {#rules}", "## Rules", "section_id"),
    ("parent", "status: DRAFT", "status: MAYBE", "invalid_status"),
    ("parent", "## Rules {#rules}", "## Rules {#governance}", "duplicate_section_id"),
])
def test_strict_rejects_broken_contract(collection, which, old, new, expected):
    root, parent, supplement = collection
    path = parent if which == "parent" else supplement
    path.write_text(path.read_text().replace(old, new))
    result = run(root, "strict")
    assert result.returncode == 1, result.stderr
    issues = json.loads(result.stdout)["issues"]
    assert any(issue["code"] == expected and issue["path"] == path.relative_to(root).as_posix()
               and issue["location"] and issue["message"] for issue in issues)


def test_legacy_inventory_does_not_weaken_strict(collection):
    root, parent, _ = collection
    legacy = root / "legacy.md"
    legacy.write_text("# Old title\n")
    legacy_result = run(root, "legacy")
    assert legacy_result.returncode == 0
    assert any(i["path"] == "legacy.md" and i["code"] == "missing_front_matter"
               for i in json.loads(legacy_result.stdout)["issues"])
    assert run(root, "strict").returncode == 1
    legacy.unlink()
    parent.write_text(parent.read_text().replace("## Rules {#rules}\n", ""))
    assert run(root, "strict").returncode == 1


def test_markdown_links_and_explicit_anchors(collection):
    root, parent, supplement = collection
    supplement.write_text(supplement.read_text() + "[Rule](../world/parent.md#rules)\n")
    assert run(root, "strict").returncode == 0
    supplement.write_text(supplement.read_text().replace("#rules)", "#missing)"))
    assert "broken_markdown_link" in codes(bible_validate.validate(root, "strict"))


def test_comment_aware_links_match_conflict_scan(collection):
    root, parent, supplement = collection
    parent.write_text(parent.read_text() + "<!--\n## Hidden heading\n-->\n### Visible heading\n")
    supplement.write_text(supplement.read_text()
                          + "<!-- [Obsolete](missing.md) -->\n"
                          + "[Visible](../world/parent.md#visible-heading)\n"
                          + "[Explicit](../world/parent.md#rules)\n")
    assert run(root, "strict").returncode == 0
    assert not [f for f in bible_conflicts.scan(root)["findings"] if f["kind"] == "broken_reference"]
    supplement.write_text(supplement.read_text() + "[Hidden](../world/parent.md#hidden-heading)\n")
    issues = json.loads(run(root, "strict").stdout)["issues"]
    assert any(i["code"] == "broken_markdown_link" and "hidden-heading" in i["message"] for i in issues)
    findings = bible_conflicts.scan(root)["findings"]
    assert any(f["kind"] == "broken_reference" and f["topic"].endswith("#hidden-heading")
               for f in findings)


def test_commented_heading_cannot_override_fact_status(collection):
    root, parent, supplement = collection
    parent.write_text(parent.read_text().replace(
        "status: DRAFT\n", "status: DRAFT\nsection_statuses: {exceptions: SUPERSEDED}\n").replace(
        "## Rules {#rules}\n", "## Rules {#rules}\n<!--\n## Fake {#exceptions}\n-->\nParent fact.\n"))
    supplement.write_text(supplement.read_text().replace("## Scope {#scope}\n",
                                                        "## Scope {#scope}\nSupplement fact.\n"))
    facts = []
    for path, doc_id, text in [(parent, "world.example", "Parent fact."),
                               (supplement, "supplement.example", "Supplement fact.")]:
        line = path.read_text().splitlines().index(text) + 1
        facts.append({"fact_key": "example.owner", "document_id": doc_id,
                      "continuity": "example.main", "snapshot": "release.1",
                      "source": {"path": path.relative_to(root).as_posix(),
                                 "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                 "start": line, "end": line}, "role": "owner"})
    (root / ".story").mkdir()
    (root / ".story/facts.json").write_text(json.dumps({"schema_version": "1", "facts": facts}))
    assert "competing_owners" in codes(bible_validate.validate(root, "strict"))
    assert "competing_owners" in {f["kind"] for f in bible_conflicts.scan(root)["findings"]}


def test_conflicts_reopen_without_writing_review_state(collection):
    root, parent, supplement = collection
    first = parent.read_text().splitlines().index("## Rules {#rules}") + 1
    second = supplement.read_text().splitlines().index("## Scope {#scope}") + 1
    def location(path, line):
        return {"path": path.relative_to(root).as_posix(),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "start": line, "end": line}
    sources = [location(parent, first), location(supplement, second)]
    finding = bible_conflicts.add_manual(root, {"continuity": "example.main", "snapshot": "release.1"},
                                        sources, "Ownership dispute", "example.owner")
    bible_conflicts.scan(root)
    bible_conflicts.resolve(root, finding, "decision.example")
    assert run(root, "strict").returncode == 0
    parent.write_text(parent.read_text() + "\nChanged source.\n")
    state = (root / ".story/conflicts.json").read_bytes()
    result = run(root, "strict")
    assert result.returncode == 1
    issues = json.loads(result.stdout)["issues"]
    assert any(i["code"] == "prose_contradiction" and "stale" in i["message"] for i in issues)
    assert (root / ".story/conflicts.json").read_bytes() == state


def test_competing_owners_fail_strict(collection):
    root, parent, supplement = collection
    facts = []
    for path, doc_id, heading in [(parent, "world.example", "## Rules {#rules}"),
                                  (supplement, "supplement.example", "## Scope {#scope}")]:
        line = path.read_text().splitlines().index(heading) + 2
        facts.append({"fact_key": "example.owner", "document_id": doc_id,
                      "continuity": "example.main", "snapshot": "release.1",
                      "source": {"path": path.relative_to(root).as_posix(),
                                 "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                 "start": line, "end": line}, "role": "owner"})
    (root / ".story").mkdir()
    (root / ".story/facts.json").write_text(json.dumps({"schema_version": "1", "facts": facts}))
    result = run(root, "strict")
    assert result.returncode == 1
    assert "competing_owners" in codes(json.loads(result.stdout))


def test_strict_detects_conflicts_outside_legacy_path_classes(collection):
    root, parent, _ = collection
    other = document(root, "unclassified/other.md", "world.other", "world",
                     ("Governance", "Rules", "Constraints", "Exceptions"))
    facts = []
    for path, doc_id in [(parent, "world.example"), (other, "world.other")]:
        line = path.read_text().splitlines().index("## Rules {#rules}") + 2
        facts.append({"fact_key": "example.owner", "document_id": doc_id,
                      "continuity": "example.main", "snapshot": "release.1",
                      "source": {"path": path.relative_to(root).as_posix(),
                                 "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                 "start": line, "end": line}, "role": "owner"})
    (root / ".story").mkdir()
    (root / ".story/facts.json").write_text(json.dumps({"schema_version": "1", "facts": facts}))
    assert run(root, "strict").returncode == 1
    root_fd = os.open(root, bible_conflicts._DIR)
    try:
        _, findings = bible_conflicts._scan(root, root_fd, facts, all_candidates=True)
    finally:
        os.close(root_fd)
    finding = next(f for f in findings if f["kind"] == "competing_owners")
    assert not any(f["kind"] == "competing_owners" for f in bible_conflicts.scan(root)["findings"])
    state = root / ".story/conflicts.json"
    before = state.read_bytes()
    assert run(root, "strict").returncode == 1
    assert state.read_bytes() == before
    subprocess.run([sys.executable, "-m", "src.bible_conflicts", "--root", str(root),
                    "scan", "--all-candidates"], capture_output=True, text=True, check=True)
    persisted = json.loads(state.read_text())["findings"]
    assert any(f["id"] == finding["id"] and f["state"] == "open" for f in persisted)
    subprocess.run([sys.executable, "-m", "src.bible_conflicts", "--root", str(root),
                    "resolve", finding["id"], "--decision-ref", "decision.example"],
                   capture_output=True, text=True, check=True)
    before = state.read_bytes()
    result = run(root, "strict")
    assert result.returncode == 0, result.stdout + result.stderr
    assert state.read_bytes() == before


def test_unreadable_inputs_fail_both_modes(collection):
    root, _, _ = collection
    (root / "invalid.md").write_bytes(b"\xff")
    for mode in ("legacy", "strict"):
        assert run(root, mode).returncode == 2
    (root / "invalid.md").unlink()
    (root / ".story").mkdir()
    (root / ".story/facts.json").write_text("{")
    for mode in ("legacy", "strict"):
        assert run(root, mode).returncode == 2


def test_migration_then_validation_and_loss_detection(tmp_path):
    original = document(tmp_path, "world/parent.md", "world.example", "world",
                        ("Governance", "Rules", "Constraints", "Exceptions"))
    data = original.read_bytes()
    spec = {"schema_version": "1", "documents": [{
        "path": "world/parent.md", "sha256": hashlib.sha256(data).hexdigest(),
        "metadata": {}, "heading_ids": {}, "insert_headings": [], "accept_unmapped": True,
    }]}
    proposal = bible_migrate.dry_run(tmp_path, spec)
    assert proposal[0]["diff"] == "" and not proposal[0]["pending"]
    staged = bible_migrate.stage(tmp_path, "trial", spec, bible_migrate._spec_digest(spec))
    assert staged["state"] == "complete"
    staged_file = tmp_path / ".story/staging/trial/files/world/parent.md"
    assert staged_file.read_bytes() == data
    assert run(staged_file.parents[1], "strict").returncode == 0
    item = bible_migrate._prepare(spec["documents"][0], data)[1]
    with pytest.raises(ValueError):
        bible_migrate._verify(data, {**item, "bytes": item["bytes"].replace(b"## Rules", b"## Lost")})
