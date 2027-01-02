"""Inventory local source candidates without granting authority."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from src import bible_conflicts, canon
from src.bible_format import validate_metadata
from src.sections import parse_sections
from src.sources import discover


def _uncovered(section, evidence):
    remaining = [(section.start_line, section.end_line)]
    for item in evidence:
        if item.path != section.path or item.sha256 != section.document_sha256:
            continue
        next_ranges = []
        for start, end in remaining:
            if item.end < start or item.start > end:
                next_ranges.append((start, end))
            else:
                if start < item.start:
                    next_ranges.append((start, item.start - 1))
                if item.end < end:
                    next_ranges.append((item.end + 1, end))
        remaining = next_ranges
    return remaining


def inventory(root):
    """Return candidate ranges not covered by eligible approved evidence."""
    discovery = discover(root)
    warnings = []
    root_fd = os.open(root, bible_conflicts._DIR)
    try:
        try:
            story_fd = os.open(".story", bible_conflicts._DIR, dir_fd=root_fd)
        except FileNotFoundError:
            story_fd = None
        try:
            try:
                if story_fd is None:
                    raise FileNotFoundError("source map missing")
                map_bytes = bible_conflicts._read_at(story_fd, "source-map.json")
            except FileNotFoundError:
                map_bytes = None
            if map_bytes is None:
                warnings.append({"code": "missing_source_map", "path": ".story/source-map.json",
                                 "message": "No source map; all sections require review."})
                evidence = ()
                grants = ()
                canon_exclusions = {}
            else:
                result = canon.resolve(root)
                if bible_conflicts._read_at(story_fd, "source-map.json") != map_bytes:
                    raise ValueError("Source map changed during inventory")
                evidence = result.evidence
                grants = canon._map(map_bytes).grants
                canon_exclusions = result.exclusions
        finally:
            if story_fd is not None:
                os.close(story_fd)

        candidates = []
        total_sections = 0
        for path in discovery.paths:
            data = bible_conflicts._read_source(root_fd, path)
            document = parse_sections(path, data)
            digest = hashlib.sha256(data).hexdigest()
            if any(item.path == path and item.sha256 != digest for item in grants):
                raise ValueError(f"Source changed during inventory: {path}")
            for diagnostic in (*document.diagnostics, *validate_metadata(document.metadata)):
                warnings.append({"code": diagnostic.code, "path": path,
                                 "location": diagnostic.location, "message": diagnostic.remedy})
            if not document.sections:
                warnings.append({"code": "no_sections", "path": path,
                                 "message": "No nonempty body sections to review."})
            total_sections += len(document.sections)
            for section in document.sections:
                for start, end in _uncovered(section, evidence):
                    candidates.append({
                        "path": path, "headings": list(section.headings),
                        "start": start, "end": end, "sha256": section.document_sha256,
                        "fact_key": "", "owner_id": "", "decision_ref": "", "approved": False,
                    })
    finally:
        os.close(root_fd)
    return {
        "counts": {"documents": len(discovery.paths), "sections": total_sections,
                   "unassigned_ranges": len(candidates), "warnings": len(warnings)},
        "discovery_exclusions": discovery.exclusions,
        "canon_exclusions": canon_exclusions,
        "warnings": warnings,
        "unassigned": candidates,
    }


def write_review(root, review_file, result):
    """Create a private candidate sheet, never a source map or ledger."""
    root_path = Path(os.path.abspath(root))
    target = Path(review_file)
    if target.is_absolute():
        try:
            target = target.relative_to(root_path)
        except ValueError as exc:
            raise ValueError("Review file must be under the workspace .story directory") from exc
    parts = target.parts
    if (len(parts) < 2 or parts[0] != ".story"
            or any(part in {"", ".", ".."} for part in parts)):
        raise ValueError("Review file must be under the workspace .story directory")
    if len(parts) == 2 and parts[1].casefold() in {"source-map.json", "ledger.json", "conflicts.json", "facts.json"}:
        raise ValueError("Review file cannot be a workspace control file")
    data = json.dumps({"kind": "unapproved_review_candidates", "candidates": result["unassigned"]},
                      ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    directory = os.open(root, bible_conflicts._DIR)
    try:
        try:
            os.mkdir(".story", 0o700, dir_fd=directory)
        except FileExistsError:
            pass
        for part in parts[:-1]:
            child = os.open(part, bible_conflicts._DIR, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--review-file", help="Create a private sheet at a path under ROOT/.story")
    args = parser.parse_args(argv)
    try:
        result = inventory(args.root)
        if args.review_file:
            write_review(args.root, args.review_file, result)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(f"Inventory error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
