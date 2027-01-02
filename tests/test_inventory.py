import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest

from src import canon, inventory
from tests.test_canon import doc, grant, setup


MICRO = Path(__file__).parent / "fixtures" / "micro"


def files(root):
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file() and not path.is_symlink()}


def test_missing_map_inventory_and_create_only_sheet(tmp_path, capsys):
    root = tmp_path / "collection"
    shutil.copytree(MICRO, root, ignore=shutil.ignore_patterns(".story"))
    unversioned = root / "story/note.md"
    unversioned.write_text("# Note\nA synthetic note.\n", encoding="utf-8")
    original = files(root)

    assert inventory.main(["--root", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["counts"]["documents"] == 5
    assert result["counts"]["sections"] == 5
    assert result["counts"]["unassigned_ranges"] == 5
    ves = next(item for item in result["unassigned"] if item["path"] == "characters/ves.md")
    assert ves["headings"] == ["Ves", "Signal"]
    assert (ves["start"], ves["end"]) == (6, 6)
    assert len(ves["sha256"]) == 64
    assert any(w["path"] == "characters/ves.md" and w["location"] == "version"
               for w in result["warnings"])
    assert any(w["path"] == "story/note.md" and w["code"] == "missing_front_matter"
               for w in result["warnings"])
    assert any(w["code"] == "missing_source_map" for w in result["warnings"])
    assert files(root) == original

    args = ["--root", str(root), "--review-file", ".story/candidates.json"]
    assert inventory.main(args) == 0
    capsys.readouterr()
    sheet_path = root / ".story/candidates.json"
    sheet = json.loads(sheet_path.read_text())
    assert sheet["kind"] == "unapproved_review_candidates"
    assert sheet["candidates"] == result["unassigned"]
    assert all(not c["approved"] and c["fact_key"] == c["owner_id"] == c["decision_ref"] == ""
               for c in sheet["candidates"])
    assert stat.S_IMODE(sheet_path.stat().st_mode) == 0o600
    assert files(root) == original | {".story/candidates.json": sheet_path.read_bytes()}
    with pytest.raises(ValueError):
        canon._map(sheet_path.read_bytes())
    (root / ".story/source-map.json").write_bytes(sheet_path.read_bytes())
    with pytest.raises(ValueError):
        canon.resolve(root)
    (root / ".story/source-map.json").unlink()
    sheet_path.write_text("manual edit\n")
    assert inventory.main(args) == 2
    assert "Inventory error" in capsys.readouterr().err
    assert sheet_path.read_text() == "manual edit\n"
    assert not (root / ".story/source-map.json").exists()
    assert not (root / ".story/ledger.json").exists()


def test_only_approved_evidence_ranges_are_excluded(tmp_path):
    path = doc(tmp_path, body="First.\nSecond.\nThird.\n")
    item = grant(tmp_path, path)
    item["start"] += 1
    item["end"] += 1
    setup(tmp_path, [item])
    before = files(tmp_path)
    result = inventory.inventory(tmp_path)
    assert [(r["start"], r["end"]) for r in result["unassigned"]] == [
        (item["start"] - 1, item["start"] - 1), (item["end"] + 1, item["end"] + 1)]
    assert files(tmp_path) == before

    item["status"] = "OPEN"
    path.write_text(path.read_text().replace("status: LOCKED", "status: OPEN"))
    item = grant(tmp_path, path, status="OPEN")
    setup(tmp_path, [item])
    result = inventory.inventory(tmp_path)
    assert result["canon_exclusions"]["non_locked"] == 1
    assert len(result["unassigned"]) == 1


def test_withheld_grant_remains_reviewable(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    path = root / "story/note.md"
    path.parent.mkdir()
    path.write_text("# Note\nLegacy synthetic text.\n")
    item = {
        "fact_key": "note.fact", "owner_id": "note.owner", "path": "story/note.md",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "start": 2, "end": 2, "status": "LOCKED", "decision_ref": "decision.one",
    }
    setup(root, [item])
    result = inventory.inventory(root)
    assert result["canon_exclusions"]["disputed"] == 1
    assert [(r["start"], r["end"]) for r in result["unassigned"]] == [(2, 2)]


def test_module_cli_on_synthetic_workspace(tmp_path):
    root = tmp_path / "collection"
    shutil.copytree(MICRO, root, ignore=shutil.ignore_patterns(".story"))
    (root / "story/note.md").write_text("# Note\nSynthetic text.\n")
    completed = subprocess.run(
        [sys.executable, "-m", "src.inventory", "--root", str(root),
         "--review-file", ".story/review.json"],
        text=True, capture_output=True, check=True,
    )
    result = json.loads(completed.stdout)
    assert {item["path"] for item in result["unassigned"]} >= {
        "characters/ves.md", "story/note.md"}
    assert (root / ".story/review.json").is_file()


def test_invalid_or_stale_map_is_an_error_not_an_empty_inventory(tmp_path, capsys):
    path = doc(tmp_path)
    setup(tmp_path, [grant(tmp_path, path)])
    path.write_text(path.read_text() + "Changed.\n")
    before = files(tmp_path)
    assert inventory.main(["--root", str(tmp_path), "--review-file", ".story/candidates.json"]) == 2
    assert "stale" in capsys.readouterr().err
    assert files(tmp_path) == before


@pytest.mark.parametrize("target", [
    "../outside.json", ".story/../outside.json", "story/file.json",
    ".story/source-map.json", ".story/ledger.json", ".story/conflicts.json", ".story/facts.json",
])
def test_rejects_outside_and_control_paths(tmp_path, target):
    root = tmp_path / "collection"
    root.mkdir()
    before = files(root)
    with pytest.raises(ValueError):
        inventory.write_review(root, target, {"unassigned": []})
    assert files(root) == before
    assert not (tmp_path / "outside.json").exists()


@pytest.mark.parametrize("filename", [
    "Source-Map.JSON", "Ledger.JsOn", "CONFLICTS.json", "Facts.JSON",
])
def test_rejects_mixed_case_controls_even_when_absent(tmp_path, capsys, filename):
    root = tmp_path / "collection"
    root.mkdir()
    story = root / ".story"
    story.mkdir()
    assert inventory.main(["--root", str(root), "--review-file", f".story/{filename}"]) == 2
    assert "workspace control file" in capsys.readouterr().err
    assert list(story.iterdir()) == []
    for name in ("source-map.json", "ledger.json", "conflicts.json", "facts.json", filename):
        assert not (story / name).exists()


def test_review_exports_keep_non_control_names_available(tmp_path):
    root = tmp_path / "collection"
    (root / ".story" / "reviews").mkdir(parents=True)
    for path in (".story/Source-Map-review.JSON", ".story/reviews/Source-Map.JSON"):
        inventory.write_review(root, path, {"unassigned": []})
        assert json.loads((root / path).read_text())["kind"] == "unapproved_review_candidates"


def test_review_destination_does_not_follow_symlinks(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ".story").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        inventory.write_review(root, ".story/review.json", {"unassigned": []})
    assert not (outside / "review.json").exists()
    (root / ".story").unlink()
    (root / ".story").mkdir()
    (root / ".story/link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        inventory.write_review(root, ".story/link/review.json", {"unassigned": []})
    assert not (outside / "review.json").exists()


def test_missing_root_invalid_utf8_and_absolute_review_path(tmp_path, capsys):
    assert inventory.main(["--root", str(tmp_path / "missing")]) == 2
    assert "Inventory error" in capsys.readouterr().err
    (tmp_path / "story").mkdir()
    source = tmp_path / "story/bad.md"
    source.write_bytes(b"\xff")
    assert inventory.main(["--root", str(tmp_path)]) == 2
    assert "Inventory error" in capsys.readouterr().err
    source.write_text("synthetic text\n")
    output = tmp_path / ".story" / "review.json"
    assert inventory.main(["--root", str(tmp_path), "--review-file", os.fspath(output)]) == 0
    assert output.exists()
