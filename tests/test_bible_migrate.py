import hashlib
import json
import subprocess
import sys

import pytest

from src import bible_migrate as migrate


FIELDS = {
    "schema_version": "1", "document_id": "character.example", "title": "Étoile",
    "kind": "character", "continuity": "example.main", "snapshot": "release.1",
    "version": "2.0", "status": "DRAFT",
}
SECTIONS = ["Identity", "Motivation", "Voice", "Behavior", "Arc", "Knowledge limits", "Revision notes"]


def fixture(root, name="characters/example.md", newline="\n"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "---", "title: Étoile", "legacy_notes: |", "  Preserve me", "---", "# Étoile", "",
        "## Identity", "Same paragraph.", "", "Same paragraph.", "", "- First", "- Second", "",
        "| a | b |", "| - | - |", "| 1 | 2 |", "", "```", "# not a heading", "```", "",
        "<!-- Keep this -->", "", "## Unusual", "Custom text.", "",
    ]
    lines.extend(f"## {title}" for title in SECTIONS[1:])
    path.write_bytes((newline.join(lines) + newline).encode())
    return path


def item(root, path):
    data = path.read_bytes()
    lines = data.decode().splitlines()
    return {
        "path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(data).hexdigest(),
        "metadata": {key: value for key, value in FIELDS.items() if key != "title"},
        "heading_ids": {str(n): line[3:].lower().replace(" ", "-")
                        for n, line in enumerate(lines, 1) if line.startswith("## ")},
        "accept_unmapped": True,
    }


def spec(*documents):
    return {"schema_version": "1", "documents": list(documents)}


def stage(root, run_id, instructions):
    return migrate.stage(root, run_id, instructions, migrate._spec_digest(instructions))


def test_dry_run_and_stage_preserve_originals_unicode_crlf_and_duplicates(tmp_path):
    path = fixture(tmp_path, newline="\r\n")
    original = path.read_bytes()
    instructions = spec(item(tmp_path, path))
    result = migrate.dry_run(tmp_path, instructions)[0]
    assert result["pending"] == []
    assert result["proposed_metadata"]["title"] == "Étoile"
    assert {u.get("heading") for u in result["unmapped"]} >= {"Unusual"}
    assert {u.get("field") for u in result["unmapped"]} >= {"legacy_notes"}
    assert result["heading_changes"] and "--- characters/example.md" in result["diff"]
    assert path.read_bytes() == original
    manifest = stage(tmp_path, "run-1", instructions)
    record = manifest["documents"][0]
    staged = (tmp_path / ".story/staging/run-1" / record["new_path"]).read_bytes()
    assert path.read_bytes() == original
    assert staged.count(b"Same paragraph.") == 2
    assert b"<!-- Keep this -->\r\n" in staged and b"# not a heading\r\n" in staged
    assert b"\n" not in staged.replace(b"\r\n", b"")
    assert record["source_sha256"] == hashlib.sha256(original).hexdigest()
    assert record["staged_sha256"] == hashlib.sha256(staged).hexdigest()
    for location in record["line_mapping"]:
        old = original.splitlines()[location["original"] - 1]
        new = staged.splitlines()[location["staged"] - 1]
        assert new == old or (old.startswith(b"## ") and new.startswith(old + b" {#"))
    assert json.loads((tmp_path / ".story/staging/run-1/manifest.json").read_text()) == manifest
    assert not (tmp_path / ".story/facts.json").exists()


def test_second_normalization_has_no_diff(tmp_path):
    path = fixture(tmp_path)
    instructions = spec(item(tmp_path, path))
    staged = migrate.dry_run(tmp_path, instructions)[0]
    assert staged["pending"] == []
    _, prepared = migrate._prepare(instructions["documents"][0], path.read_bytes())
    path.write_bytes(prepared["bytes"])
    again = {"path": "characters/example.md", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
             "metadata": {}, "accept_unmapped": True}
    assert migrate.dry_run(tmp_path, spec(again))[0]["diff"] == ""


def test_headerless_legacy_input_is_preserved(tmp_path):
    path = fixture(tmp_path)
    path.write_text(path.read_text().split("---\n", 2)[2])
    original = path.read_bytes()
    instruction = item(tmp_path, path)
    instruction["metadata"] = FIELDS.copy()
    result = migrate.dry_run(tmp_path, spec(instruction))[0]
    assert not result["pending"]
    manifest = stage(tmp_path, "headerless", spec(instruction))
    staged = (tmp_path / ".story/staging/headerless" / manifest["documents"][0]["new_path"]).read_bytes()
    assert staged.endswith(original.replace(b"## Identity\n", b"## Identity {#identity}\n")
                           .replace(b"## Unusual\n", b"## Unusual {#unusual}\n")
                           .replace(b"## Motivation\n", b"## Motivation {#motivation}\n")
                           .replace(b"## Voice\n", b"## Voice {#voice}\n")
                           .replace(b"## Behavior\n", b"## Behavior {#behavior}\n")
                           .replace(b"## Arc\n", b"## Arc {#arc}\n")
                           .replace(b"## Knowledge limits\n", b"## Knowledge limits {#knowledge-limits}\n")
                           .replace(b"## Revision notes\n", b"## Revision notes {#revision-notes}\n"))
    assert path.read_bytes() == original


def test_review_is_required_for_missing_or_conflicting_metadata_and_unmapped(tmp_path):
    path = fixture(tmp_path)
    instruction = item(tmp_path, path)
    instruction["metadata"].pop("document_id")
    instruction["metadata"]["title"] = "Different title"
    instruction["accept_unmapped"] = False
    result = migrate.dry_run(tmp_path, spec(instruction))[0]
    assert "missing_field:document_id" in result["pending"]
    assert "conflicting_metadata:title" in result["pending"]
    assert "unmapped_content_requires_review" in result["pending"]
    with pytest.raises(ValueError, match="pending"):
        stage(tmp_path, "pending", spec(instruction))
    assert not (tmp_path / ".story/staging/pending").exists()


def test_reviewer_can_insert_missing_headings(tmp_path):
    path = fixture(tmp_path)
    text = path.read_text().replace("## Motivation\n", "")
    path.write_text(text)
    instruction = item(tmp_path, path)
    before = text.splitlines().index("## Voice") + 1
    instruction["insert_headings"] = [{"before_line": before, "title": "Motivation", "id": "motivation"}]
    result = migrate.dry_run(tmp_path, spec(instruction))[0]
    assert not result["pending"]
    assert any("insert" in change for change in result["heading_changes"])


def test_body_declarations_and_preamble_require_explicit_review(tmp_path):
    path = fixture(tmp_path)
    text = path.read_text().replace("# Étoile\n", "# Étoile\n\nStatus: LOCKED\n", 1)
    path.write_text(text)
    instruction = item(tmp_path, path)
    instruction["accept_unmapped"] = False
    result = migrate.dry_run(tmp_path, spec(instruction))[0]
    assert "body_declaration_requires_review:status" in result["pending"]
    assert any("preamble" in value for value in result["unmapped"])
    instruction["accept_unmapped"] = True
    instruction["metadata"]["status"] = "DRAFT"
    instruction["reviewed_declarations"] = ["status"]
    assert not migrate.dry_run(tmp_path, spec(instruction))[0]["pending"]


def test_reviewer_can_add_missing_title_without_changing_prose(tmp_path):
    path = fixture(tmp_path)
    path.write_text(path.read_text().replace("# Étoile\n", "", 1))
    instruction = item(tmp_path, path)
    instruction["insert_headings"] = [{"before_line": 6, "title": "Étoile", "level": 1}]
    assert not migrate.dry_run(tmp_path, spec(instruction))[0]["pending"]


def test_verification_rejects_missing_duplicate_paragraph(tmp_path):
    path = fixture(tmp_path)
    instruction = item(tmp_path, path)
    data = path.read_bytes()
    _, prepared = migrate._prepare(instruction, data)
    prepared["bytes"] = prepared["bytes"].replace(b"Same paragraph.\n", b"", 1)
    with pytest.raises(ValueError, match="lost source"):
        migrate._verify(data, prepared)


def test_stale_source_and_duplicate_or_failed_batch_are_not_completed(tmp_path, monkeypatch):
    first = fixture(tmp_path)
    second = fixture(tmp_path, "characters/two.md")
    instructions = spec(item(tmp_path, first), item(tmp_path, second))
    second.write_bytes(second.read_bytes() + b"changed\n")
    with pytest.raises(ValueError, match="digest changed"):
        stage(tmp_path, "stale", instructions)
    assert not (tmp_path / ".story/staging/stale").exists()
    with pytest.raises(ValueError, match="Duplicate"):
        stage(tmp_path, "duplicate", spec(item(tmp_path, first), item(tmp_path, first)))
    instructions = spec(item(tmp_path, first), item(tmp_path, second))
    original_create = migrate._create_file
    calls = 0

    def fail_second(directory, name, data):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected failure")
        original_create(directory, name, data)

    monkeypatch.setattr(migrate, "_create_file", fail_second)
    with pytest.raises(OSError, match="injected"):
        stage(tmp_path, "failed", instructions)
    assert not (tmp_path / ".story/staging/failed/manifest.json").exists()


def test_corrupt_written_copy_never_publishes_manifest(tmp_path, monkeypatch):
    path = fixture(tmp_path)
    original_create = migrate._create_file

    def corrupt(directory, name, data):
        if name == "example.md":
            data = data.replace(b"Same paragraph.\n", b"", 1)
        original_create(directory, name, data)

    monkeypatch.setattr(migrate, "_create_file", corrupt)
    with pytest.raises(ValueError, match="Staged copy differs"):
        stage(tmp_path, "corrupt", spec(item(tmp_path, path)))
    assert not (tmp_path / ".story/staging/corrupt/manifest.json").exists()


def test_corrupt_manifest_never_publishes_completion_marker(tmp_path, monkeypatch):
    path = fixture(tmp_path)
    original_create = migrate._create_file

    def corrupt(directory, name, data):
        original_create(directory, name, data[:-1] if name == ".manifest.tmp" else data)

    monkeypatch.setattr(migrate, "_create_file", corrupt)
    with pytest.raises(ValueError, match="Incomplete manifest"):
        stage(tmp_path, "bad-manifest", spec(item(tmp_path, path)))
    assert not (tmp_path / ".story/staging/bad-manifest/manifest.json").exists()


def test_insert_inside_code_fence_stays_pending(tmp_path):
    path = fixture(tmp_path)
    instruction = item(tmp_path, path)
    line = path.read_text().splitlines().index("# not a heading") + 1
    instruction["insert_headings"] = [{"before_line": line, "title": "Extra", "id": "extra"}]
    assert f"heading_insertion_inside_fence:{line}" in migrate.dry_run(tmp_path, spec(instruction))[0]["pending"]


def test_symlinks_and_existing_run_are_rejected(tmp_path):
    path = fixture(tmp_path)
    instruction = spec(item(tmp_path, path))
    stage(tmp_path, "existing", instruction)
    with pytest.raises(FileExistsError):
        stage(tmp_path, "existing", instruction)
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / "characters").symlink_to(tmp_path / "characters", target_is_directory=True)
    with pytest.raises(OSError):
        migrate.dry_run(root, instruction)
    (root / "characters").unlink()
    (root / ".story").symlink_to(outside, target_is_directory=True)
    real = fixture(root)
    with pytest.raises(OSError):
        stage(root, "bad", spec(item(root, real)))
    assert list(outside.iterdir()) == []


def test_cli_supports_batch_preview_and_explicit_stage(tmp_path):
    path = fixture(tmp_path)
    (tmp_path / ".story").mkdir()
    (tmp_path / ".story/instructions.json").write_text(json.dumps(spec(item(tmp_path, path))))
    base = [sys.executable, "-m", "src.bible_migrate", "--root", str(tmp_path)]
    preview = subprocess.run(base + ["dry-run", ".story/instructions.json"], capture_output=True, text=True)
    assert preview.returncode == 0
    result = json.loads(preview.stdout)
    assert result["documents"][0]["diff"]
    assert not (tmp_path / ".story/staging").exists()
    staged = subprocess.run(base + ["stage", ".story/instructions.json", "--run-id", "cli-run",
                                    "--spec-sha256", result["spec_sha256"]],
                            capture_output=True, text=True)
    assert staged.returncode == 0
    assert json.loads(staged.stdout) == {"state": "complete", "documents": 1}


def test_changed_reviewer_specification_rejected(tmp_path):
    path = fixture(tmp_path)
    instructions = spec(item(tmp_path, path))
    digest = migrate._spec_digest(instructions)
    instructions["documents"][0]["metadata"]["status"] = "OPEN"
    with pytest.raises(ValueError, match="specification changed"):
        migrate.stage(tmp_path, "changed", instructions, digest)
    assert not (tmp_path / ".story").exists()


def test_unknown_yaml_types_are_preserved_and_preview_is_json_serializable(tmp_path):
    path = fixture(tmp_path)
    path.write_text(path.read_text().replace("legacy_notes: |", "legacy_date: 2020-01-02\nlegacy_notes: |"))
    instructions = spec(item(tmp_path, path))
    report = migrate.dry_run(tmp_path, instructions)[0]
    assert "2020-01-02" in json.dumps(report)
    manifest = stage(tmp_path, "yaml-types", instructions)
    staged = (tmp_path / ".story/staging/yaml-types" / manifest["documents"][0]["new_path"]).read_text()
    assert "legacy_date: 2020-01-02\n" in staged
