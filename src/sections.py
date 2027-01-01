"""Parse reviewable Markdown sections without deciding their authority."""

from dataclasses import dataclass
import hashlib
from pathlib import PurePosixPath
from typing import Any

from src.bible_format import Diagnostic, read_metadata
from src.bible_migrate import _headings


@dataclass(frozen=True)
class Section:
    path: str
    document_sha256: str
    headings: tuple[str, ...]
    start_line: int
    end_line: int
    body: str


@dataclass(frozen=True)
class ParsedDocument:
    metadata: dict[str, Any]
    diagnostics: tuple[Diagnostic, ...]
    sections: tuple[Section, ...]


def parse_sections(path: str, data: bytes) -> ParsedDocument:
    """Parse original UTF-8 bytes for a root-relative POSIX path.

    An initial UTF-8 BOM is ignored for interpretation but retained in source
    slices. Section ranges contain body lines only, not the heading itself. Preamble
    has empty ancestry; sections without non-whitespace body are omitted.
    A document with malformed front matter is kept whole for review, with
    diagnostics, rather than interpreting any of its lines as headings.
    """
    parts = path.split("/")
    if (not path or PurePosixPath(path).is_absolute()
            or any(part in {"", ".", ".."} for part in parts)):
        raise ValueError("Expected a root-relative POSIX path")

    text = data.decode("utf-8")
    lines = text.splitlines(keepends=True)
    interpreted = text.removeprefix("\ufeff")
    parsed = read_metadata(interpreted)
    interpreted_lines = interpreted.splitlines(keepends=True)
    start = len(interpreted_lines) - len(parsed.body.splitlines(keepends=True))
    digest = hashlib.sha256(data).hexdigest()
    malformed = any(d.code != "missing_front_matter" for d in parsed.diagnostics)
    headings = [] if malformed else _headings(interpreted_lines, start)
    sections = []
    ancestry = []
    body_start = start

    def append_section(end):
        body = "".join(lines[body_start:end])
        if body.strip():
            sections.append(Section(
                path, digest, tuple(title for _, title in ancestry),
                body_start + 1, end, body,
            ))

    for index, level, title in headings:
        append_section(index)
        while ancestry and ancestry[-1][0] >= level:
            ancestry.pop()
        ancestry.append((level, title))
        body_start = index + 1
    append_section(len(lines))
    return ParsedDocument(parsed.metadata, parsed.diagnostics, tuple(sections))
