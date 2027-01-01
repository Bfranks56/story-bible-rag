import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest

from src import bible_audit


FIXTURES = Path(__file__).parent / "fixtures" / "legacy_bibles"


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / "collection"
    shutil.copytree(FIXTURES, root)
    return root


def hashes(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*.md") if not path.is_symlink()
    }


def test_complete_stable_inventory_preserves_originals(collection):
    before = hashes(collection)
    result = bible_audit.scan(collection)
    assert result == bible_audit.scan(collection)
    assert hashes(collection) == before
    assert result["markdown_files"] == len(before) == 9
    assert result["classifications"] == {
        "active_candidates": 3, "supplements": 1, "historical_copies": 1,
        "drafts": 1, "exercises": 1, "scripts": 1, "unclassified": 1,
    }
    documents = {doc["path"]: doc for doc in result["documents"]}
    assert set(documents) == set(before)
    assert {path: doc["sha256"] for path, doc in documents.items()} == before
    ves = documents["characters/ves.md"]
    assert ves["front_matter_keys"] == ["title", "version", "status"]
    assert [h["level"] for h in ves["headings"]] == [1, 2, 2]
    assert len(ves["repeated_headings"]) == 2
    assert {"contradictory_version_declarations", "contradictory_status_declarations"} <= set(ves["diagnostics"])
    assert [d["value"] for d in ves["declarations"] if d["field"] == "version"] == ["2", "3"]
    assert [ref["value"] for ref in ves["version_references"]] == ["version 1"]
    assert ves["unresolved_links"] == [{"line": 16, "target": "missing.md", "reason": "missing_target"}]
    assert not documents["world/relay_supplement.md"]["missing_title"]
    assert documents["world/relay_supplement.md"]["front_matter_keys"] == ["title"]
    assert documents["story/untitled.md"]["missing_title"]
    assert "malformed_front_matter" in documents["story/malformed.md"]["diagnostics"]
    assert not documents["story/malformed.md"]["missing_title"]
    assert documents["characters/archive/ves_LOCKED.md"]["classification"] == "historical_copies"


def test_control_directories_symlinks_and_inaccessible_are_reported(collection, tmp_path, monkeypatch):
    (collection / ".story" / "reports").mkdir(parents=True)
    (collection / ".story" / "reports" / "generated.md").write_text("# Generated")
    (tmp_path / "outside.md").write_text("# Outside")
    (collection / "characters" / "external.md").symlink_to(tmp_path / "outside.md")
    (collection / "outside-dir").symlink_to(tmp_path, target_is_directory=True)
    blocked = collection / "characters" / "blocked.md"
    blocked.write_text("# Blocked")
    actual_open = bible_audit.os.open

    def guarded_open(path, flags, *args, **kwargs):
        if path == "blocked.md":
            raise PermissionError(13, "Permission denied")
        return actual_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(bible_audit.os, "open", guarded_open)
    result = bible_audit.scan(collection)
    assert result["markdown_files"] == 10
    assert sum(result["classifications"].values()) + len(result["inaccessible"]) == 10
    assert result["inaccessible"] == [{"path": "characters/blocked.md", "operation": "read", "error": "Permission denied"}]
    assert {item["path"] for item in result["skipped"]} == {"characters/external.md", "outside-dir"}


def test_links_declarations_and_yaml_diagnostics(collection):
    source = collection / "story" / "edge.md"
    source.write_text(
        "---\ntitle: First\ntitle: Second\nversion: 4\nversion: 5\n---\n"
        "# Heading\n# Heading\n[second](#heading-1) [bad](#missing)\n"
        "[definition][ref] [unknown][nope]\n[ref]: ../world/relay_supplement.md#relay\n"
        "[external](https://example.invalid/x) [escape](../../outside.md)\n",
        encoding="utf-8",
    )
    doc = next(d for d in bible_audit.scan(collection)["documents"] if d["path"] == "story/edge.md")
    assert "duplicate_front_matter_key" in doc["diagnostics"]
    assert "contradictory_version_declarations" in doc["diagnostics"]
    assert [(item["target"], item["reason"]) for item in doc["unresolved_links"]] == [
        ("#missing", "missing_anchor"), ("nope", "missing_reference_definition"),
        ("../../outside.md", "outside_root"),
    ]


def test_cli_read_only_private_report_and_collision(collection, capsys):
    before = hashes(collection)
    assert bible_audit.main(["--root", str(collection)]) == 0
    assert json.loads(capsys.readouterr().out)["markdown_files"] == 9
    assert not (collection / ".story").exists()
    assert bible_audit.main(["--root", str(collection), "--report", "audit.json"]) == 0
    report_path = collection / ".story" / "reports" / "audit.json"
    report = report_path.read_bytes()
    assert json.loads(report)["markdown_files"] == 9
    assert stat.S_IMODE(report_path.stat().st_mode) == 0o600
    assert bible_audit.main(["--root", str(collection), "--report", "audit.json"]) == 1
    assert report_path.read_bytes() == report
    assert hashes(collection) == before


@pytest.mark.parametrize("name", ["../escape.json", "/absolute.json", ".", "a\\b"])
def test_report_rejects_unsafe_names(collection, name):
    assert bible_audit.main(["--root", str(collection), "--report", name]) == 1
    assert not (collection / ".story").exists()


def test_report_rejects_symlink_control_directory(collection, tmp_path):
    (collection / ".story").symlink_to(tmp_path, target_is_directory=True)
    assert bible_audit.main(["--root", str(collection), "--report", "audit.json"]) == 1
    assert not (tmp_path / "reports").exists()


def test_missing_root_and_bad_utf8(collection, capsys):
    (collection / "story" / "invalid.md").write_bytes(b"\xff")
    doc = next(d for d in bible_audit.scan(collection)["documents"] if d["path"] == "story/invalid.md")
    assert doc["diagnostics"] == ["invalid_utf8"]
    assert doc["sha256"] == hashlib.sha256(b"\xff").hexdigest()
    assert bible_audit.main(["--root", str(collection / "missing")]) == 1
    assert "Audit failed" in capsys.readouterr().err


def test_module_entrypoint_and_markdown_extensions(collection):
    (collection / "story" / "extra.MARKDOWN").write_text(
        "# Extra\n`[not a link](missing.md)`\n[shortcut]\n[shortcut]: missing.md\n"
        "[nested [label]](missing(one).md)\n[split](\nmissing.md)\n"
    )
    run = subprocess.run(
        [sys.executable, "-m", "src.bible_audit", "--root", str(collection)],
        check=True, capture_output=True, text=True,
    )
    assert json.loads(run.stdout)["markdown_files"] == 10
    doc = next(d for d in bible_audit.scan(collection)["documents"] if d["path"] == "story/extra.MARKDOWN")
    assert doc["unresolved_links"] == [
        {"line": 3, "target": "missing.md", "reason": "missing_target"},
        {"line": 5, "target": "missing(one).md", "reason": "missing_target"},
        {"line": 6, "target": "missing.md", "reason": "missing_target"},
    ]
