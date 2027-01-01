from pathlib import Path

import pytest

from src import ingest, sources


def write(root, path):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# Fictional\nA synthetic detail.\n", encoding="utf-8")
    return target


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / "collection"
    write(root, "characters/ves.md")
    write(root, "characters/notes/extra.MARKDOWN")
    write(root, "world/relay_supplement.md")
    write(root, "story/pier.md")
    write(root, "characters/notes/archive/old_LOCKED.md")
    write(root, "characters/drafts/draft.md")
    write(root, "story/scripts/scene.md")
    write(root, "story/exercises/alternate.md")
    write(root, "world/proposals/new.md")
    write(root, "world/staging/review.md")
    write(root, "story/.hidden/secret.md")
    write(root, "story/scene_proposal.md")
    write(root, ".story/staging/run/files/story/review.md")
    write(root, "other/unclassified.md")
    outside = write(tmp_path, "outside.md")
    (root / "characters" / "outside.md").symlink_to(outside)
    (root / "world" / "outside-dir").symlink_to(tmp_path, target_is_directory=True)
    return root


def test_discovery_is_sorted_pruned_and_read_only(collection, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("discovery must not parse, embed, or sleep")

    monkeypatch.setattr(ingest, "parse_markdown_file", forbidden)
    monkeypatch.setattr(ingest, "get_embeddings_batch", forbidden)
    monkeypatch.setattr(ingest.time, "sleep", forbidden)
    result = sources.discover(collection)
    assert result == sources.discover(collection)
    assert result.paths == [
        "characters/notes/extra.MARKDOWN", "characters/ves.md",
        "story/pier.md", "world/relay_supplement.md",
    ]
    assert result.exclusions == {
        "drafts": 1, "exercises": 1, "hidden": 1, "historical_copies": 1,
        "review_or_proposal": 3, "scripts": 1, "symlink": 2,
    }


@pytest.mark.parametrize("entrypoint", ["parse_all", "main"])
def test_legacy_entrypoints_only_parse_and_embed_candidates(collection, monkeypatch, entrypoint):
    parsed, embedded = [], []

    def parse(path, get_embeds=False, *, source):
        parsed.append(Path(path).relative_to(collection).as_posix())
        text = source.read()
        if get_embeds:
            ingest.get_embeddings_batch([text])
        return [{"header": "Fictional", "content": text, "level": 1}]

    monkeypatch.setattr(ingest, "parse_markdown_file", parse)
    monkeypatch.setattr(ingest, "get_embeddings_batch", lambda texts: embedded.extend(texts))
    monkeypatch.setattr(ingest, "create_faiss_index", lambda sections: (object(), sections))
    monkeypatch.setattr(ingest, "save_index_and_metadata", lambda *args: None)
    expected = sources.discover(collection).paths
    if entrypoint == "main":
        assert ingest.main(["--root", str(collection)]) == 0
        assert len(embedded) == len(expected)
    else:
        assert len(ingest.parse_all_bible_files(collection)) == len(expected)
        assert not embedded
    assert parsed == expected


def test_empty_and_missing_roots_are_distinct(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert sources.discover(empty) == sources.Discovery([], {})
    assert ingest.main(["--root", str(empty)]) == 1
    assert "No eligible source candidates" in capsys.readouterr().err
    with pytest.raises(FileNotFoundError):
        sources.discover(tmp_path / "missing")
    assert ingest.main(["--root", str(tmp_path / "missing")]) == 1
    assert "Source discovery failed" in capsys.readouterr().err


@pytest.mark.parametrize("replace_directory", [False, True])
def test_candidate_replaced_by_symlink_is_never_opened(collection, tmp_path, replace_directory):
    outside = write(tmp_path, "external/file.md")
    if replace_directory:
        write(collection, "characters/replace-me/file.md")
        candidate = "characters/replace-me/file.md"
        assert candidate in sources.discover(collection).paths
        target = collection / "characters" / "replace-me"
        (target / "file.md").unlink()
        target.rmdir()
        target.symlink_to(outside.parent, target_is_directory=True)
    else:
        target = collection / "characters" / "ves.md"
        candidate = "characters/ves.md"
        assert candidate in sources.discover(collection).paths
        target.unlink()
        target.symlink_to(outside)
    with pytest.raises(OSError):
        with sources.open_candidate(collection, candidate):
            pytest.fail("symlink followed")


def test_symlinked_source_root_is_not_traversed(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    outside = tmp_path / "outside"
    write(outside, "file.md")
    (root / "characters").symlink_to(outside, target_is_directory=True)
    result = sources.discover(root)
    assert result.paths == []
    assert result.exclusions == {"symlink": 1}


@pytest.mark.parametrize("relative_root", [
    "archive",
    "archive/snapshot",
    ".story/staging/run/files",
    ".story/staging/run/files/nested",
    "staging/run/files",
    "review-copies/batch",
    "drafts",
    "drafts/snapshot",
    "proposals",
    "scripts",
    "exercises",
    ".hidden",
    "characters/archive/snapshot",
    "characters/notes/old-copy/snapshot",
    "world/review/snapshot",
])
def test_excluded_collection_roots_never_reach_legacy_consumers(
    collection, monkeypatch, capsys, relative_root,
):
    root = collection / relative_root
    write(root, "story/pier.md")
    parsed, embedded = [], []
    monkeypatch.setattr(ingest, "parse_markdown_file", lambda *args, **kwargs: parsed.append(args))
    monkeypatch.setattr(ingest, "get_embeddings_batch", lambda *args, **kwargs: embedded.append(args))

    with pytest.raises(ValueError, match="Source root"):
        sources.discover(root)
    with pytest.raises(ValueError, match="Source root"):
        with sources.open_candidate(root, "story/pier.md"):
            pytest.fail("excluded candidate opened")
    with pytest.raises(ValueError, match="Source root"):
        ingest.parse_all_bible_files(root)
    assert ingest.main(["--root", str(root)]) == 1
    assert "Source discovery failed: Source root" in capsys.readouterr().err
    assert not parsed
    assert not embedded


@pytest.mark.parametrize("parent", [
    "archive", "staging", "review-copies", "drafts", "proposals",
    "scripts", "exercises", ".hidden",
])
def test_unrelated_excluded_named_parent_does_not_reject_collection(tmp_path, parent):
    root = tmp_path / parent / "ordinary" / "collection"
    write(root, "story/pier.md")
    assert sources.discover(root).paths == ["story/pier.md"]
    with sources.open_candidate(root, "story/pier.md") as source:
        assert "synthetic detail" in source.read()


def test_non_excluded_nested_collection_root_remains_usable(collection):
    root = collection / "world" / "active"
    write(root, "story/pier.md")
    assert sources.discover(root).paths == ["story/pier.md"]
    with sources.open_candidate(root, "story/pier.md") as source:
        assert "synthetic detail" in source.read()


def test_symlinked_ancestor_cannot_hide_staging_layout(collection, tmp_path):
    staged = collection / ".story/staging/run/files"
    write(staged, "story/pier.md")
    alias = tmp_path / "alias"
    alias.symlink_to(collection / ".story/staging/run", target_is_directory=True)
    with pytest.raises(ValueError, match="staging"):
        sources.discover(alias / "files")
    with pytest.raises(ValueError, match="staging"):
        with sources.open_candidate(alias / "files", "story/pier.md"):
            pytest.fail("staged candidate opened")


@pytest.mark.parametrize("relative_root", ["characters/archive/snapshot", "drafts/snapshot", ".hidden/snapshot"])
def test_symlinked_ancestor_cannot_hide_excluded_collection_path(collection, tmp_path, relative_root):
    root = collection / relative_root
    write(root, "story/pier.md")
    alias = tmp_path / "alias"
    alias.symlink_to(root.parent, target_is_directory=True)
    rebased = alias / root.name
    with pytest.raises(ValueError, match="Source root"):
        sources.discover(rebased)
    with pytest.raises(ValueError, match="Source root"):
        with sources.open_candidate(rebased, "story/pier.md"):
            pytest.fail("excluded candidate opened")
