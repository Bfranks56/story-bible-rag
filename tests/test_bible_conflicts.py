import hashlib
import json
import stat
import subprocess
import sys

import pytest

from src import bible_conflicts as conflicts


def document(root, name, doc_id, text, *, continuity="example.main", snapshot="release.1",
             status="LOCKED", extra=""):
    path = root / "characters" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '---\nschema_version: "1"\n'
        f'document_id: {doc_id}\ntitle: Example\nkind: character\n'
        f'continuity: {continuity}\nsnapshot: {snapshot}\nversion: "1"\n'
        f"status: {status}\n{extra}---\n# Example\n## Signal {{#signal}}\n{text}\n",
        encoding="utf-8",
    )
    return path


def source(root, path):
    data = path.read_bytes()
    line = len(data.decode().splitlines())
    return {"path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(data).hexdigest(),
            "start": line, "end": line}


def declare(root, entries):
    control = root / ".story"
    control.mkdir(exist_ok=True)
    (control / "facts.json").write_text(json.dumps({"schema_version": "1", "facts": entries}))


def fact(root, path, doc_id, value, *, role="owner", key="pilot.ves.signal"):
    item = {"fact_key": key, "document_id": doc_id, "continuity": "example.main",
            "snapshot": "release.1", "source": source(root, path), "role": role}
    if value is not None:
        item["value"] = {"domain": "signal.pattern", "item": value}
    return item


def kinds(result):
    return [f["kind"] for f in result["findings"]]


def test_scoped_owners_values_history_and_reference(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "Two short flashes mean extraction.")
    second = document(tmp_path, "two.md", "pilot.two", "Three long flashes mean extraction.")
    history = document(tmp_path, "history.md", "pilot.old", "The old signal was different.", status="SUPERSEDED")
    document(tmp_path, "alternate.md", "pilot.alt", "A different signal.", continuity="example.other")
    ref = document(tmp_path, "ref.md", "pilot.ref", "[Owner](one.md#signal)",
                   extra="links:\n  - pilot.one\n")
    declare(tmp_path, [fact(tmp_path, first, "pilot.one", "two-short"),
                       fact(tmp_path, second, "pilot.two", "three-long"),
                       fact(tmp_path, ref, "pilot.ref", None, role="reference"),
                       fact(tmp_path, history, "pilot.old", "three-long")])
    result = conflicts.scan(tmp_path)
    assert kinds(result).count("competing_owners") == 1
    assert kinds(result).count("inconsistent_values") == 1
    assert kinds(result).count("historical_difference") == 1
    assert "broken_reference" not in kinds(result)
    assert all(f["scope"] == {"continuity": "example.main", "snapshot": "release.1"}
               for f in result["findings"])
    assert conflicts.scan(tmp_path) == result
    assert stat.S_IMODE((tmp_path / ".story/conflicts.json").stat().st_mode) == 0o600


def test_only_same_value_domain_is_compared(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "First text.")
    second = document(tmp_path, "two.md", "pilot.two", "Second text.")
    a = fact(tmp_path, first, "pilot.one", "two-short")
    b = fact(tmp_path, second, "pilot.two", "three-long")
    b["value"]["domain"] = "other.domain"
    declare(tmp_path, [a, b])
    assert "competing_owners" in kinds(conflicts.scan(tmp_path))
    assert "inconsistent_values" not in kinds(conflicts.scan(tmp_path))


def test_changed_declaration_creates_new_open_finding(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "First text.")
    second = document(tmp_path, "two.md", "pilot.two", "Second text.")
    a = fact(tmp_path, first, "pilot.one", "one")
    b = fact(tmp_path, second, "pilot.two", "two")
    declare(tmp_path, [a, b])
    initial = next(f for f in conflicts.scan(tmp_path)["findings"] if f["kind"] == "inconsistent_values")
    first_state = json.loads((tmp_path / ".story/conflicts.json").read_text())["scan_state"]
    conflicts.resolve(tmp_path, initial["id"], "decision.1")
    assert json.loads((tmp_path / ".story/conflicts.json").read_text())["scan_state"] == first_state
    b["value"]["item"] = "three"
    declare(tmp_path, [a, b])
    findings = [f for f in conflicts.scan(tmp_path)["findings"] if f["kind"] == "inconsistent_values"]
    second_state = json.loads((tmp_path / ".story/conflicts.json").read_text())["scan_state"]
    assert first_state["facts_sha256"] != second_state["facts_sha256"]
    assert first_state["sources"] == second_state["sources"]
    assert len(findings) == 2
    assert {f["state"] for f in findings} == {"open", "reviewed"}


def test_manual_findings_survive_rescans_and_stale_sources(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "The signal requests help.")
    second = document(tmp_path, "two.md", "pilot.two", "The signal is not a request for help.")
    locations = [source(tmp_path, first), source(tmp_path, second)]
    scope = {"continuity": "example.main", "snapshot": "release.1"}
    finding_id = conflicts.add_manual(tmp_path, scope, locations, "Possible paraphrased contradiction", "signal")
    for _ in range(2):
        found = next(f for f in conflicts.scan(tmp_path)["findings"] if f["id"] == finding_id)
        assert found["state"] == "open" and found["fact_keys"] == []
    conflicts.review_sheet(tmp_path, "comparison.html")
    html = (tmp_path / ".story/reports/comparison.html").read_text()
    assert "The signal requests help." in html
    assert "The signal is not a request for help." in html
    with pytest.raises(FileExistsError):
        conflicts.review_sheet(tmp_path, "comparison.html")
    first.write_text(first.read_text() + "Additional text.\n")
    result = conflicts.scan(tmp_path)
    assert finding_id in result["stale"]
    assert next(f for f in result["findings"] if f["id"] == finding_id)["state"] == "open"
    with pytest.raises(ValueError, match="Stale"):
        conflicts.resolve(tmp_path, finding_id, "decision.1")


def test_review_requires_explicit_decision_and_changed_sources_are_stale(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "One signal.")
    second = document(tmp_path, "two.md", "pilot.two", "Another signal.")
    finding_id = conflicts.add_manual(tmp_path, {"continuity": "example.main", "snapshot": "release.1"},
                                      [source(tmp_path, first), source(tmp_path, second)], "Different", "signal")
    with pytest.raises(ValueError):
        conflicts.resolve(tmp_path, finding_id, "")
    conflicts.resolve(tmp_path, finding_id, "decision.7")
    found = next(f for f in conflicts.scan(tmp_path)["findings"] if f["id"] == finding_id)
    assert found["state"] == "reviewed" and found["decision_ref"] == "decision.7"
    second.write_text(second.read_text() + "Changed.\n")
    result = conflicts.scan(tmp_path)
    assert finding_id in result["stale"]
    reopened = next(f for f in result["findings"] if f["id"] == finding_id)
    assert reopened["state"] == "open" and reopened["decision_history"] == ["decision.7"]
    conflicts.resolve(tmp_path, finding_id, "decision.8", [source(tmp_path, first), source(tmp_path, second)])
    result = conflicts.scan(tmp_path)
    assert finding_id not in result["stale"]
    assert next(f for f in result["findings"] if f["id"] == finding_id)["state"] == "reviewed"


def test_detects_duplicates_aliases_passages_broken_links_and_unknown_scope(tmp_path):
    passage = "A remarkably long identical fictional passage is repeated in these synthetic documents."
    document(tmp_path, "one.md", "pilot.same", passage,
             extra="aliases:\n  - id: alias.one\n    name: Shared\nlinks:\n  - missing.owner\n")
    document(tmp_path, "two.md", "pilot.same", passage)
    document(tmp_path, "three.md", "pilot.three", "Other content.",
             extra="aliases:\n  - id: alias.other\n    name: Shared\n")
    (tmp_path / "characters/legacy.md").write_text("# No metadata\n")
    result = conflicts.scan(tmp_path)
    assert {"duplicate_document_id", "ambiguous_alias", "repeated_passage",
            "broken_reference", "unknown_scope"} <= set(kinds(result))


def test_invalid_sidecar_is_rejected_and_old_findings_are_preserved(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "Some signal.")
    second = document(tmp_path, "two.md", "pilot.two", "Other signal.")
    finding_id = conflicts.add_manual(tmp_path, {"continuity": "example.main", "snapshot": "release.1"},
                                      [source(tmp_path, first), source(tmp_path, second)], "Possible", "signal")
    before = (tmp_path / ".story/conflicts.json").read_bytes()
    (tmp_path / ".story/facts.json").write_text('{"schema_version":"1","facts":[],"facts":[]}')
    with pytest.raises(ValueError, match="Duplicate JSON"):
        conflicts.scan(tmp_path)
    assert (tmp_path / ".story/conflicts.json").read_bytes() == before
    assert finding_id in before.decode()


def test_stale_declaration_does_not_remove_existing_finding(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "One signal.")
    second = document(tmp_path, "two.md", "pilot.two", "Other signal.")
    declare(tmp_path, [fact(tmp_path, first, "pilot.one", "one"),
                       fact(tmp_path, second, "pilot.two", "two")])
    initial = conflicts.scan(tmp_path)
    conflict = next(f for f in initial["findings"] if f["kind"] == "inconsistent_values")
    first.write_text(first.read_text() + "A change.\n")
    result = conflicts.scan(tmp_path)
    assert conflict["id"] in result["stale"]
    assert "stale_declaration" in kinds(result)


def test_symlink_and_report_escaping_are_safe(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / ".story").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        conflicts.scan(root)
    assert not list(outside.iterdir())


def test_historical_section_override_is_not_a_current_conflict(tmp_path):
    text = "A remarkably long identical fictional passage is repeated in these synthetic documents."
    first = document(tmp_path, "one.md", "pilot.one", text)
    second = document(tmp_path, "two.md", "pilot.two", text,
                      extra="section_statuses:\n  signal: SUPERSEDED\n")
    declare(tmp_path, [fact(tmp_path, first, "pilot.one", "one"),
                       fact(tmp_path, second, "pilot.two", "two")])
    result = conflicts.scan(tmp_path)
    assert "historical_difference" in kinds(result)
    assert "inconsistent_values" not in kinds(result)
    assert "competing_owners" not in kinds(result)
    assert "repeated_passage" not in kinds(result)


def test_cli_counts_only_and_private_html_escapes_text(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "<script>alert(1)</script>")
    second = document(tmp_path, "two.md", "pilot.two", "Another signal.")
    scope = {"continuity": "example.main", "snapshot": "release.1"}
    conflicts.add_manual(tmp_path, scope, [source(tmp_path, first), source(tmp_path, second)],
                         "Possible <conflict>", "signal")
    run = subprocess.run([sys.executable, "-m", "src.bible_conflicts", "--root", str(tmp_path), "scan"],
                         capture_output=True, text=True, check=True)
    assert json.loads(run.stdout)["open"] >= 1
    assert "<script>" not in run.stdout and "one.md" not in run.stdout
    conflicts.review_sheet(tmp_path, "review.html")
    sheet = (tmp_path / ".story/reports/review.html").read_text()
    assert "&lt;script&gt;" in sheet and "<script>" not in sheet
    assert "&lt;conflict&gt;" in sheet


def test_invalid_record_types_and_cross_section_ranges_are_rejected(tmp_path):
    first = document(tmp_path, "one.md", "pilot.one", "First signal.")
    first.write_text(first.read_text() + "## Other {#other}\nAnother signal.\n")
    entry = fact(tmp_path, first, "pilot.one", "one")
    entry["role"] = []
    declare(tmp_path, [entry])
    with pytest.raises(ValueError, match="role"):
        conflicts.scan(tmp_path)
    entry["role"] = "owner"
    entry["source"]["start"] -= 2
    declare(tmp_path, [entry])
    with pytest.raises(ValueError, match="section heading"):
        conflicts.scan(tmp_path)
