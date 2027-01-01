"""Verify that derived content stays local and synthetic fixtures remain trackable."""

from pathlib import Path
import os
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


def git(*args, cwd=ROOT, check=True):
    return subprocess.run(
        ["git", "-c", f"core.excludesFile={os.devnull}", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
    )


def test_tracked_data_contains_only_gitkeep():
    if not (ROOT / ".git").exists():
        pytest.skip("Source-only export has no Git checkout")

    tracked = git("ls-files", "-z", "--", "data", "private-evals", ".story").stdout
    assert set(filter(None, tracked.split("\0"))) == {"data/.gitkeep"}


@pytest.mark.parametrize(
    "path",
    [
        "data/metadata.pkl",
        "data/story_bible.index",
        "data/test_embeddings.json",
        "data/threads/thread.json",
        "data/nested/.gitkeep",
        "private-evals/questions.json",
        ".story/reports/audit.json",
        ".vscode/settings.json",
        ".idea/workspace.xml",
        "local.code-workspace",
        ".venv/bin/python",
        "venv/bin/python",
    ],
)
def test_local_paths_are_ignored(tmp_path, path):
    git("-c", "init.templateDir=", "init", "--quiet", cwd=tmp_path)
    (tmp_path / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    git("check-ignore", "--no-index", "--", path, cwd=tmp_path)


@pytest.mark.parametrize(
    "path",
    [
        "data/.gitkeep",
        "tests/fixtures/data/metadata.pkl",
        "tests/fixtures/private-evals/questions.json",
        "tests/fixtures/micro/.story/source-map.json",
    ],
)
def test_allowed_paths_are_not_ignored(tmp_path, path):
    git("-c", "init.templateDir=", "init", "--quiet", cwd=tmp_path)
    (tmp_path / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    result = git(
        "check-ignore", "--no-index", "--", path, cwd=tmp_path, check=False
    )
    assert result.returncode == 1, result.stderr
