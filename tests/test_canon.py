import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from src import bible_conflicts as conflicts
from src import canon, ledger


MICRO = Path(__file__).parent / "fixtures" / "micro"
CONTINUITY = "example.main"
SNAPSHOT = "release.1"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def decision(kind, identifier, **fields):
    return {"id": identifier, "continuity": CONTINUITY, "snapshot": SNAPSHOT,
            "actor": "author", "timestamp": "2027-01-01T00:00:00Z",
            "reason": "Synthetic review", "kind": kind, **fields}


def doc(root, name="ves.md", *, status="LOCKED", extra="", body="Two flashes.\n"):
    path = root / "characters" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '---\nschema_version: "1"\ndocument_id: pilot.ves\ntitle: Ves\n'
        'kind: character\ncontinuity: example.main\nsnapshot: release.1\n'
        f'version: "1"\nstatus: {status}\n{extra}---\n# Ves\n## Signal {{#signal}}\n{body}',
        encoding="utf-8",
    )
    return path


def grant(root, path, *, key="pilot.ves.signal", owner="pilot.ves", status="LOCKED", ref="decision.one"):
    data = path.read_bytes()
    line = data.decode().splitlines().index("## Signal {#signal}") + 2
    return {"fact_key": key, "owner_id": owner, "path": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(data).hexdigest(), "start": line, "end": line,
            "status": status, "decision_ref": ref}


def setup(root, grants, *, decisions=None):
    story = root / ".story"
    story.mkdir(exist_ok=True)
    write_json(story / "source-map.json", {"schema_version": "1", "continuity": CONTINUITY,
                                            "snapshot": SNAPSHOT, "grants": grants})
    if decisions is None:
        decisions = [decision("approve_grant", g["decision_ref"],
                              grant={k: v for k, v in g.items() if k != "decision_ref"}) for g in grants]
    write_json(story / "ledger.json", {"schema_version": "1", "decisions": decisions})
    conflicts.scan(root)
    return story


def replace(path, update):
    data = json.loads(path.read_text())
    update(data)
    write_json(path, data)


def reviewed(root, finding, reviewed_sources):
    conflicts.resolve(root, finding["id"], "decision.review", reviewed_sources)
    replace(root / ".story/ledger.json", lambda data: data["decisions"].append(
        decision("resolve_finding", "decision.review", finding_id=finding["id"],
                 reviewed_sources=reviewed_sources)))


def test_locked_grants_deduplicate_and_stable_ids_are_not_claim_verification(tmp_path):
    path = doc(tmp_path)
    first = grant(tmp_path, path)
    first["aliases"] = ["Ves"]
    second = grant(tmp_path, path, key="pilot.ves.birthplace", ref="decision.two")
    setup(tmp_path, [first, second])
    result = canon.resolve(tmp_path)
    assert len(result.evidence) == 1
    evidence = result.evidence[0]
    assert evidence.body == "Two flashes.\n"
    assert evidence.fact_keys == ("pilot.ves.birthplace", "pilot.ves.signal")
    assert evidence.ownership == (
        canon.Ownership("pilot.ves.birthplace", "pilot.ves", ()),
        canon.Ownership("pilot.ves.signal", "pilot.ves", ("Ves",)),
    )
    assert len(evidence.citation_id) == 64
    assert canon.resolve(tmp_path) == result
    assert "birthplace" not in evidence.body


def test_empty_map_is_valid_without_ledger_or_review(tmp_path):
    doc(tmp_path)
    story = tmp_path / ".story"
    story.mkdir()
    write_json(story / "source-map.json", {"schema_version": "1", "continuity": CONTINUITY,
                                           "snapshot": SNAPSHOT, "grants": []})
    result = canon.resolve(tmp_path)
    assert not result.evidence and result.exclusions["unmapped"] == 1


@pytest.mark.parametrize("status", ["DRAFT", "OPEN", "ELEVATED", "SUPERSEDED", "REJECTED"])
def test_non_locked_grants_are_never_evidence(tmp_path, status):
    path = doc(tmp_path, status=status)
    setup(tmp_path, [grant(tmp_path, path, status=status)])
    result = canon.resolve(tmp_path)
    assert not result.evidence and result.exclusions["non_locked"] == 1


def test_unmapped_old_locked_and_draft_cannot_be_cited(tmp_path):
    tmp_path = tmp_path / "collection"
    shutil.copytree(MICRO, tmp_path, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".story"))
    path = tmp_path / "characters/ves.md"
    data = path.read_bytes()
    g = {"fact_key": "pilot.ves.signal", "owner_id": "pilot.ves",
         "path": "characters/ves.md", "sha256": hashlib.sha256(data).hexdigest(),
         "start": 6, "end": 6, "status": "LOCKED", "decision_ref": "decision.one"}
    setup(tmp_path, [g])
    result = canon.resolve(tmp_path)
    assert not result.evidence  # Legacy unknown scope requires reviewed range.
    findings = json.loads((tmp_path / ".story/conflicts.json").read_text())["findings"]
    finding = next(f for f in findings if f["kind"] == "unknown_scope" and f["sources"][0]["path"] == g["path"])
    reviewed(tmp_path, finding, [{k: g[k] for k in ("path", "sha256", "start", "end")}])
    result = canon.resolve(tmp_path)
    assert [e.path for e in result.evidence] == ["characters/ves.md"]
    assert result.exclusions["unmapped"] >= 1
    for path in ("characters/archive/ves_LOCKED.md", "characters/drafts/ves.md"):
        changed = copy.deepcopy(g)
        changed["path"] = path
        setup(tmp_path, [changed])
        with pytest.raises(ValueError, match="discoverable"):
            canon.resolve(tmp_path)


@pytest.mark.parametrize("mutation,match", [
    (lambda g: g.update(status="INVALID"), "status"),
    (lambda g: g.update(start=1, end=2), "range"),
    (lambda g: g.update(sha256="0" * 64), "changed"),
    (lambda g: g.update(path="characters/missing.md"), "discoverable"),
    (lambda g: g.update(owner_id="pilot.other"), "scope or owner"),
])
def test_invalid_grants_block_snapshot(tmp_path, mutation, match):
    path = doc(tmp_path)
    g = grant(tmp_path, path)
    mutation(g)
    setup(tmp_path, [g])
    with pytest.raises(ValueError, match=match):
        canon.resolve(tmp_path)


def test_duplicate_owners_block_even_if_one_is_disputed(tmp_path):
    first = doc(tmp_path, "one.md")
    second = doc(tmp_path, "two.md")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    setup(tmp_path, [grant(tmp_path, first), grant(tmp_path, second, owner="pilot.other", ref="decision.two")])
    with pytest.raises(ValueError, match="Multiple active owners"):
        canon.resolve(tmp_path)


def test_changed_source_and_inventory_fail_closed(tmp_path):
    path = doc(tmp_path)
    setup(tmp_path, [grant(tmp_path, path)])
    path.write_text(path.read_text() + "Changed.\n")
    with pytest.raises(ValueError, match="stale"):
        canon.resolve(tmp_path)
    conflicts.scan(tmp_path)
    with pytest.raises(ValueError, match="changed"):
        canon.resolve(tmp_path)


@pytest.mark.parametrize("alter", [
    lambda d: d["decisions"].clear(),
    lambda d: d["decisions"][0].update(continuity="example.other"),
    lambda d: d["decisions"][0]["grant"].update(end=999),
    lambda d: d["decisions"][0].update(kind="resolve_finding"),
    lambda d: d["decisions"].append(copy.deepcopy(d["decisions"][0])),
    lambda d: d["decisions"][0].update(actor="model"),
    lambda d: d["decisions"][0].update(timestamp="2027-99-99T00:00:00Z"),
])
def test_bad_ledger_never_grants_authority(tmp_path, alter):
    path = doc(tmp_path)
    story = setup(tmp_path, [grant(tmp_path, path)])
    replace(story / "ledger.json", alter)
    with pytest.raises(ValueError):
        canon.resolve(tmp_path)


def test_open_and_reviewed_findings_withhold_only_affected_ranges(tmp_path):
    first = doc(tmp_path, "one.md", body="First signal.\nOther fact.\n")
    second = doc(tmp_path, "two.md", body="A different signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    g1 = grant(tmp_path, first)
    g2 = grant(tmp_path, first, key="pilot.ves.other", ref="decision.two")
    g2["start"] += 1
    g2["end"] += 1
    setup(tmp_path, [g1, g2])
    s1 = {k: g1[k] for k in ("path", "sha256", "start", "end")}
    s2 = {k: grant(tmp_path, second)[k] for k in ("path", "sha256", "start", "end")}
    finding_id = conflicts.add_manual(tmp_path, {"continuity": CONTINUITY, "snapshot": SNAPSHOT},
                                      [s1, s2], "Possible conflict", "signal")
    finding = next(f for f in conflicts.scan(tmp_path)["findings"] if f["id"] == finding_id)
    assert [e.fact_keys for e in canon.resolve(tmp_path).evidence] == [("pilot.ves.other",)]
    conflicts.resolve(tmp_path, finding_id, "decision.review")
    assert [e.fact_keys for e in canon.resolve(tmp_path).evidence] == [("pilot.ves.other",)]
    reviewed(tmp_path, finding, [s1, s2])
    assert len(canon.resolve(tmp_path).evidence) == 2
    replace(tmp_path / ".story/ledger.json", lambda d: d["decisions"][-1]["reviewed_sources"][0].update(end=999))
    assert [e.fact_keys for e in canon.resolve(tmp_path).evidence] == [("pilot.ves.other",)]


def test_stale_scan_and_facts_or_invalid_findings_block(tmp_path):
    path = doc(tmp_path)
    story = setup(tmp_path, [grant(tmp_path, path)])
    write_json(story / "facts.json", {"schema_version": "1", "facts": []})
    with pytest.raises(ValueError, match="stale"):
        canon.resolve(tmp_path)
    conflicts.scan(tmp_path)
    doc(tmp_path, "added.md")
    with pytest.raises(ValueError, match="stale"):
        canon.resolve(tmp_path)
    conflicts.scan(tmp_path)
    replace(story / "conflicts.json", lambda d: d.update(findings=[{}]))
    with pytest.raises(ValueError):
        canon.resolve(tmp_path)


def test_ledger_requires_unique_json_and_utc():
    with pytest.raises(ValueError):
        ledger.read_ledger(b'{"schema_version":"1","decisions":[],"decisions":[]}')


@pytest.mark.parametrize("field,value", [
    ("continuity", "example.other"), ("snapshot", "release.other"),
    ("status", "OPEN"),
])
def test_explicit_source_metadata_cannot_be_overridden_by_approval(tmp_path, field, value):
    path = doc(tmp_path)
    path.write_text(path.read_text().replace(
        {"continuity": "continuity: example.main", "snapshot": "snapshot: release.1",
         "status": "status: LOCKED"}[field], f"{field}: {value}"))
    setup(tmp_path, [grant(tmp_path, path)])
    with pytest.raises(ValueError, match="contradicts"):
        canon.resolve(tmp_path)


def test_section_status_override_is_enforced(tmp_path):
    path = doc(tmp_path, extra="section_statuses:\n  signal: OPEN\n")
    setup(tmp_path, [grant(tmp_path, path)])
    with pytest.raises(ValueError, match="status"):
        canon.resolve(tmp_path)
    setup(tmp_path, [grant(tmp_path, path, status="OPEN")])
    assert not canon.resolve(tmp_path).evidence


def test_ranges_cannot_span_sections(tmp_path):
    path = doc(tmp_path, body="First.\n## Other {#other}\nSecond.\n")
    g = grant(tmp_path, path)
    g["end"] += 2
    setup(tmp_path, [g])
    with pytest.raises(ValueError, match="one section"):
        canon.resolve(tmp_path)


def test_legacy_approval_does_not_override_open_unknown_scope(tmp_path):
    path = doc(tmp_path)
    path.write_text("# Ves\n## Signal {#signal}\nTwo flashes.\n")
    g = grant(tmp_path, path)
    story = setup(tmp_path, [g])
    assert not canon.resolve(tmp_path).evidence
    finding = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                   if f["kind"] == "unknown_scope")
    source = {k: g[k] for k in ("path", "sha256", "start", "end")}
    reviewed(tmp_path, finding, [source])
    assert len(canon.resolve(tmp_path).evidence) == 1
    (story / "ledger.json").unlink()
    with pytest.raises(FileNotFoundError):
        canon.resolve(tmp_path)


@pytest.mark.parametrize("legacy_header", ["", "---\ntitle: Ves\ncontinuity: example.main\n---\n"])
def test_unknown_scope_can_be_explicitly_reviewed_after_normalization(tmp_path, legacy_header):
    root = tmp_path / "collection"
    root.mkdir()
    path = doc(root)
    normalized = path.read_text()
    path.write_text(legacy_header + "# Ves\n## Signal {#signal}\nTwo flashes.\n")
    story = setup(root, [grant(root, path)])
    original = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                    if f["kind"] == "unknown_scope")
    assert not canon.resolve(root).evidence
    path.write_text(normalized)
    new_grant = grant(root, path)
    setup(root, [new_grant])
    assert not canon.resolve(root).evidence
    persisted = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                     if f["id"] == original["id"])
    assert persisted["scope"] == original["scope"] and persisted["sources"] == original["sources"]
    new_source = {k: new_grant[k] for k in ("path", "sha256", "start", "end")}
    with pytest.raises(ValueError):
        conflicts.resolve(root, original["id"], "decision.review")
    conflicts.resolve(root, original["id"], "decision.review", [new_source])
    assert not canon.resolve(root).evidence
    entry = decision("resolve_finding", "decision.review", finding_id=original["id"],
                     reviewed_sources=[new_source])
    entry["continuity"] = "example.other"
    replace(story / "ledger.json", lambda d: d["decisions"].append(entry))
    assert not canon.resolve(root).evidence
    replace(story / "ledger.json", lambda d: d["decisions"][-1].update(continuity=CONTINUITY))
    assert len(canon.resolve(root).evidence) == 1
    replace(story / "ledger.json", lambda d: d["decisions"].pop(0))
    with pytest.raises(ValueError, match="matching author decision"):
        canon.resolve(root)


def test_changed_unknown_scope_cannot_be_reviewed_without_verified_scope(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    path = doc(root)
    path.write_text("# Ves\n## Signal {#signal}\nTwo flashes.\n")
    story = setup(root, [grant(root, path)])
    finding = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                   if f["kind"] == "unknown_scope")
    path.write_text(path.read_text().replace("Two flashes.", "Three flashes."))
    g = grant(root, path)
    setup(root, [g])
    source = {k: g[k] for k in ("path", "sha256", "start", "end")}
    with pytest.raises(ValueError, match="scope"):
        conflicts.resolve(root, finding["id"], "decision.review", [source])
    # Even a manually edited review record and a matching ledger entry cannot bypass the gate.
    def pretend_reviewed(data):
        item = next(f for f in data["findings"] if f["id"] == finding["id"])
        item.update(state="reviewed", decision_ref="decision.review", reviewed_sources=[source])
    replace(story / "conflicts.json", pretend_reviewed)
    replace(story / "ledger.json", lambda d: d["decisions"].append(
        decision("resolve_finding", "decision.review", finding_id=finding["id"], reviewed_sources=[source])))
    assert not canon.resolve(root).evidence
    persisted = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                     if f["id"] == finding["id"])
    with conflicts._workspace(root) as (root_fd, _):
        documents = conflicts._documents(root, root_fd)
    decisions = ledger.read_ledger((story / "ledger.json").read_bytes())
    assert canon._withheld(g, [persisted], decisions, CONTINUITY, SNAPSHOT, documents)


def test_partial_unknown_scope_cannot_discard_known_continuity(tmp_path):
    path = doc(tmp_path)
    normalized = path.read_text()
    path.write_text("---\ntitle: Ves\ncontinuity: example.other\n---\n"
                    "# Ves\n## Signal {#signal}\nTwo flashes.\n")
    story = setup(tmp_path, [grant(tmp_path, path)])
    finding = next(f for f in json.loads((story / "conflicts.json").read_text())["findings"]
                   if f["kind"] == "unknown_scope")
    path.write_text(normalized)
    g = grant(tmp_path, path)
    setup(tmp_path, [g])
    source = {k: g[k] for k in ("path", "sha256", "start", "end")}
    with pytest.raises(ValueError, match="scope"):
        conflicts.resolve(tmp_path, finding["id"], "decision.review", [source])
    assert not canon.resolve(tmp_path).evidence


def test_disputed_fact_key_withholds_other_ranges_without_resolution(tmp_path):
    first = doc(tmp_path, "one.md", body="First signal.\nOther range.\n")
    second = doc(tmp_path, "two.md", body="Different signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    g = grant(tmp_path, first)
    g["start"] += 1
    g["end"] += 1
    setup(tmp_path, [g])
    s1 = {k: grant(tmp_path, first)[k] for k in ("path", "sha256", "start", "end")}
    s2 = {k: grant(tmp_path, second)[k] for k in ("path", "sha256", "start", "end")}
    finding_id = conflicts.add_manual(tmp_path, {"continuity": CONTINUITY, "snapshot": SNAPSHOT},
                                      [s1, s2], "Conflict", "signal", [g["fact_key"]])
    finding = next(f for f in conflicts.scan(tmp_path)["findings"] if f["id"] == finding_id)
    assert not canon.resolve(tmp_path).evidence
    reviewed(tmp_path, finding, [s1, s2])
    assert not canon.resolve(tmp_path).evidence


def test_discovery_and_ledger_reject_symlinks(tmp_path):
    path = doc(tmp_path)
    story = setup(tmp_path, [grant(tmp_path, path)])
    ledger_path = story / "ledger.json"
    target = tmp_path / "ledger-copy.json"
    target.write_bytes(ledger_path.read_bytes())
    ledger_path.unlink()
    ledger_path.symlink_to(target)
    with pytest.raises(OSError):
        canon.resolve(tmp_path)


def test_scan_and_review_records_are_required(tmp_path):
    tmp_path = tmp_path / "collection"
    tmp_path.mkdir()
    path = doc(tmp_path)
    story = setup(tmp_path, [grant(tmp_path, path)])
    replace(story / "conflicts.json", lambda d: d.update(scan_state=None))
    with pytest.raises(ValueError, match="scan"):
        canon.resolve(tmp_path)
    (story / "conflicts.json").unlink()
    with pytest.raises(FileNotFoundError):
        canon.resolve(tmp_path)


def declaration(root, path, owner, key="pilot.ves.signal"):
    source = grant(root, path)
    return {"fact_key": key, "document_id": owner, "continuity": CONTINUITY,
            "snapshot": SNAPSHOT, "source": {k: source[k] for k in ("path", "sha256", "start", "end")},
            "role": "owner"}


def test_missing_current_automatic_finding_is_withheld_read_only(tmp_path):
    first = doc(tmp_path, "one.md", body="First signal.\n")
    second = doc(tmp_path, "two.md", body="Second signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    third = doc(tmp_path, "three.md", body="Unrelated fact.\n")
    third.write_text(third.read_text().replace("pilot.ves", "pilot.third"))
    grants = [grant(tmp_path, first), grant(tmp_path, third, key="pilot.third.fact",
                                            owner="pilot.third", ref="decision.two")]
    story = setup(tmp_path, grants)
    write_json(story / "facts.json", {"schema_version": "1", "facts": [
        declaration(tmp_path, first, "pilot.ves"), declaration(tmp_path, second, "pilot.other")]})
    conflicts.scan(tmp_path)
    state = json.loads((story / "conflicts.json").read_text())
    assert any(f["kind"] == "competing_owners" for f in state["findings"])
    state["findings"] = [f for f in state["findings"] if f["kind"] != "competing_owners"]
    write_json(story / "conflicts.json", state)
    before = (story / "conflicts.json").read_bytes()
    result = canon.resolve(tmp_path)
    assert [e.fact_keys for e in result.evidence] == [("pilot.third.fact",)]
    assert result.exclusions["disputed"] == 1
    assert (story / "conflicts.json").read_bytes() == before


@pytest.mark.parametrize("excluded", [
    "archive/old_LOCKED.md", "drafts/old.md", "exercises/old.md", "proposals/old.md",
])
def test_excluded_duplicate_is_not_recomputed_as_current(tmp_path, excluded):
    root = tmp_path / "collection"
    root.mkdir()
    current = doc(root, "one.md", body="Current signal.\n")
    old = doc(root, excluded, body="Old signal.\n")
    story = setup(root, [grant(root, current)])
    write_json(story / "facts.json", {"schema_version": "1", "facts": [
        declaration(root, current, "pilot.ves"), declaration(root, old, "pilot.ves")]})
    conflicts.scan(root)
    # Keep the test focused on recomputation; persisted findings are never discarded by the gate.
    state = json.loads((story / "conflicts.json").read_text())
    state["findings"] = [f for f in state["findings"]
                         if not any(s["path"] == f"characters/{excluded}" for s in f["sources"])]
    write_json(story / "conflicts.json", state)
    assert len(canon.resolve(root).evidence) == 1
    with conflicts._workspace(root) as (root_fd, _):
        _, strict = conflicts._scan(root, root_fd, conflicts._declarations(
            json.loads((story / "facts.json").read_text())), all_candidates=True)
    assert any(f["kind"] == "duplicate_document_id" for f in strict)


def test_excluded_inventory_changes_require_rescan_and_persisted_disputes_remain(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    current = doc(root, "one.md", body="Current signal.\n")
    old = doc(root, "archive/old_LOCKED.md", body="Old signal.\n")
    story = setup(root, [grant(root, current)])
    assert len(canon.resolve(root).evidence) == 1
    old.write_text(old.read_text() + "Historical note.\n")
    with pytest.raises(ValueError, match="stale"):
        canon.resolve(root)
    conflicts.scan(root)
    assert len(canon.resolve(root).evidence) == 1
    g = grant(root, current)
    source = {k: g[k] for k in ("path", "sha256", "start", "end")}
    finding = conflicts._finding("prose_contradiction", {"continuity": CONTINUITY, "snapshot": SNAPSHOT},
                                 [], [source], "Explicit manual dispute", "signal", "manual")
    replace(story / "conflicts.json", lambda d: d["findings"].append(finding))
    assert not canon.resolve(root).evidence


def test_missing_eligible_declaration_remains_a_detected_dispute(tmp_path):
    first = doc(tmp_path, "one.md", body="First signal.\n")
    second = doc(tmp_path, "two.md", body="Second signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    story = setup(tmp_path, [grant(tmp_path, first)])
    write_json(story / "facts.json", {"schema_version": "1", "facts": [
        declaration(tmp_path, first, "pilot.ves"), declaration(tmp_path, second, "pilot.other")]})
    conflicts.scan(tmp_path)
    second.unlink()
    conflicts.scan(tmp_path)
    replace(story / "conflicts.json", lambda d: d.update(findings=[]))
    result = canon.resolve(tmp_path)
    assert not result.evidence and result.exclusions["disputed"] == 1


def test_recomputed_finding_preserves_verified_decision(tmp_path):
    first = doc(tmp_path, "one.md", body="First signal.\n")
    second = doc(tmp_path, "two.md", body="Second signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    story = setup(tmp_path, [grant(tmp_path, first)])
    write_json(story / "facts.json", {"schema_version": "1", "facts": [
        declaration(tmp_path, first, "pilot.ves"), declaration(tmp_path, second, "pilot.other")]})
    finding = next(f for f in conflicts.scan(tmp_path, all_candidates=True)["findings"]
                   if f["kind"] == "competing_owners")
    assert not canon.resolve(tmp_path).evidence
    reviewed(tmp_path, finding, finding["sources"])
    assert len(canon.resolve(tmp_path).evidence) == 1


def test_section_override_cannot_cross_real_h1(tmp_path):
    path = doc(tmp_path, status="DRAFT", extra="section_statuses:\n  signal: LOCKED\n",
               body="Two flashes.\n# Other\nDraft-only prose.\n")
    g = grant(tmp_path, path)
    g["start"] += 2
    g["end"] += 2
    setup(tmp_path, [g])
    with pytest.raises(ValueError, match="section"):
        canon.resolve(tmp_path)


@pytest.mark.parametrize("status", ["SUPERSEDED", "REJECTED"])
def test_historical_document_cannot_be_revived_by_section(tmp_path, status):
    tmp_path = tmp_path / "collection"
    tmp_path.mkdir()
    path = doc(tmp_path, status=status, extra="section_statuses:\n  signal: LOCKED\n")
    setup(tmp_path, [grant(tmp_path, path)])
    with pytest.raises(ValueError, match="status"):
        canon.resolve(tmp_path)


@pytest.mark.parametrize("extra,body", [
    ("section_statuses:\n  typo: OPEN\n", "Two flashes.\n"),
    ("section_statuses:\n  signal: OPEN\n",
     "Two flashes.\n## Repeated {#signal}\nOther text.\n"),
    ("section_statuses:\n  missing: OPEN\n",
     "Two flashes.\n```\n## Hidden {#missing}\n```\n"),
])
def test_section_overrides_require_unique_real_h2(tmp_path, extra, body):
    path = doc(tmp_path, extra=extra, body=body)
    setup(tmp_path, [grant(tmp_path, path)])
    with pytest.raises(ValueError, match="unique H2"):
        canon.resolve(tmp_path)


def test_draft_document_can_have_a_reviewed_locked_section(tmp_path):
    tmp_path = tmp_path / "collection"
    tmp_path.mkdir()
    path = doc(tmp_path, status="DRAFT", extra="section_statuses:\n  signal: LOCKED\n")
    setup(tmp_path, [grant(tmp_path, path)])
    assert len(canon.resolve(tmp_path).evidence) == 1


@pytest.mark.parametrize("field,new_value", [
    ("continuity", "example.other"), ("snapshot", "release.other"),
])
def test_open_dispute_survives_scope_change_and_needs_new_review(tmp_path, field, new_value):
    first = doc(tmp_path, "one.md", body="First signal.\n")
    second = doc(tmp_path, "two.md", body="Second signal.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    third = doc(tmp_path, "three.md", body="Unrelated fact.\n")
    third.write_text(third.read_text().replace("pilot.ves", "pilot.third")
                     .replace(f"{field}: {CONTINUITY if field == 'continuity' else SNAPSHOT}",
                              f"{field}: {new_value}"))
    story = setup(tmp_path, [grant(tmp_path, first)])
    s1 = {k: grant(tmp_path, first)[k] for k in ("path", "sha256", "start", "end")}
    s2 = {k: grant(tmp_path, second)[k] for k in ("path", "sha256", "start", "end")}
    finding_id = conflicts.add_manual(tmp_path, {"continuity": CONTINUITY, "snapshot": SNAPSHOT},
                                      [s1, s2], "Possible conflict", "signal")
    conflicts.scan(tmp_path)
    first.write_text(first.read_text().replace(
        f"{field}: {CONTINUITY if field == 'continuity' else SNAPSHOT}", f"{field}: {new_value}"))
    new_grants = [grant(tmp_path, first), grant(tmp_path, third, key="pilot.third.fact",
                                                owner="pilot.third", ref="decision.two")]
    setup(tmp_path, new_grants)
    replace(story / "source-map.json", lambda d: d.update({field: new_value}))
    replace(story / "ledger.json", lambda d: [entry.update({field: new_value}) for entry in d["decisions"]])
    result = canon.resolve(tmp_path)
    assert [e.fact_keys for e in result.evidence] == [("pilot.third.fact",)]
    updated = {k: new_grants[0][k] for k in ("path", "sha256", "start", "end")}
    conflicts.resolve(tmp_path, finding_id, "decision.review", [updated, s2])
    review_decision = decision("resolve_finding", "decision.review",
                               finding_id=finding_id, reviewed_sources=[updated, s2])
    replace(story / "ledger.json", lambda d: d["decisions"].append(review_decision))
    assert [e.fact_keys for e in canon.resolve(tmp_path).evidence] == [("pilot.third.fact",)]
    replace(story / "ledger.json", lambda d: d["decisions"][-1].update({field: new_value}))
    assert len(canon.resolve(tmp_path).evidence) == 2


def test_edited_finding_scope_does_not_hide_same_current_source(tmp_path):
    path = doc(tmp_path)
    story = setup(tmp_path, [grant(tmp_path, path)])
    source = {k: grant(tmp_path, path)[k] for k in ("path", "sha256", "start", "end")}
    finding = conflicts._finding("prose_contradiction", {"continuity": "example.other", "snapshot": SNAPSHOT},
                                 [], [source], "Possible contradiction", "signal", "manual")
    replace(story / "conflicts.json", lambda d: d["findings"].append(finding))
    assert not canon.resolve(tmp_path).evidence
