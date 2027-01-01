"""Discover candidate sources, not approved canon or an index."""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
import stat

if __package__:
    from .bible_audit import _classify, _DIRECTORY_FLAGS, _FILE_FLAGS, _MARKDOWN_SUFFIXES
else:
    from bible_audit import _classify, _DIRECTORY_FLAGS, _FILE_FLAGS, _MARKDOWN_SUFFIXES


_ROOTS = ("characters", "world", "story")
_EXCLUDED = {"historical_copies", "drafts", "exercises", "scripts"}
_REVIEW_WORDS = {"proposal", "proposals", "staging", "staged", "review"}


@dataclass
class Discovery:
    paths: list[str]
    exclusions: dict[str, int]


def _reason(path):
    parts = PurePosixPath(path).parts
    if any(part.startswith(".") for part in parts):
        return "hidden"
    words = set(re.findall(r"[a-z0-9]+", path.lower()))
    if words & _REVIEW_WORDS:
        return "review_or_proposal"
    category = _classify(path)
    if category in _EXCLUDED:
        return category
    return None


def is_candidate_path(path):
    """Check P1.1 path eligibility without asserting that the file exists."""
    if not isinstance(path, str) or "\\" in path:
        return False
    parts = path.split("/")
    return (len(parts) >= 2 and parts[0] in _ROOTS
            and all(part not in {"", ".", ".."} for part in parts)
            and not _reason(path) and PurePosixPath(path).suffix.lower() in _MARKDOWN_SUFFIXES)


def _validate_root(root):
    """Reject known excluded collection layouts, not unrelated parent names."""
    selected = Path(root).resolve()
    components = selected.parts
    for index, name in enumerate(components):
        if (name.lower() == ".story" and index + 1 < len(components)
                and components[index + 1].lower() == "staging"):
            raise ValueError("Source root is inside a staging area")
    if selected.name and _reason(selected.name):
        raise ValueError("Source root is an excluded collection area")
    for parent in selected.parents:
        relative = selected.relative_to(parent).as_posix()
        if not _reason(relative):
            continue
        for marker in (*_ROOTS, ".story"):
            try:
                info = os.stat(parent / marker, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(info.st_mode):
                raise ValueError("Source root is inside an excluded collection area")


def discover(root):
    """Return sorted relative candidates and counts of excluded entries.

    Counts are entries, not files: excluded directories are pruned and counted once.
    A missing or unreadable root raises OSError; an excluded root raises
    ValueError; an empty root returns no paths.
    """
    _validate_root(root)
    root_fd = os.open(root, _DIRECTORY_FLAGS)
    paths, counts = [], Counter()

    def walk(directory_fd, prefix):
        with os.scandir(directory_fd) as entries:
            names = sorted(entry.name for entry in entries)
        for name in names:
            path = f"{prefix}/{name}"
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                counts["symlink"] += 1
            elif reason := _reason(path):
                counts[reason] += 1
            elif stat.S_ISDIR(info.st_mode):
                child = os.open(name, _DIRECTORY_FLAGS, dir_fd=directory_fd)
                try:
                    walk(child, path)
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                if PurePosixPath(name).suffix.lower() in _MARKDOWN_SUFFIXES:
                    paths.append(path)
            else:
                counts["not_regular"] += 1

    try:
        for name in _ROOTS:
            try:
                info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode):
                counts["symlink"] += 1
            elif stat.S_ISDIR(info.st_mode):
                child = os.open(name, _DIRECTORY_FLAGS, dir_fd=root_fd)
                try:
                    walk(child, name)
                finally:
                    os.close(child)
            else:
                counts["not_directory"] += 1
    finally:
        os.close(root_fd)
    return Discovery(sorted(paths), dict(sorted(counts.items())))


@contextmanager
def open_candidate(root, path):
    """Open a discovered file without following replaced path components."""
    _validate_root(root)
    if not is_candidate_path(path):
        raise ValueError("Invalid source candidate")
    parts = PurePosixPath(path).parts
    directory = os.open(root, _DIRECTORY_FLAGS)
    try:
        for part in parts[:-1]:
            child = os.open(part, _DIRECTORY_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], _FILE_FLAGS, dir_fd=directory)
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise OSError("Source candidate is not a regular file")
            yield stream
    finally:
        os.close(directory)
