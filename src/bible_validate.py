"""Read-only validation of a local story-bible collection."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
import posixpath
import re
import sys
from urllib.parse import unquote, urlsplit

from src import bible_audit, bible_conflicts
from src.bible_format import read_metadata, validate_metadata, validate_supplement_parent
from src.bible_migrate import _comment_lines_and_boundaries, _headings, _SECTIONS


_SECTION = re.compile(r"^(.*?)\s+\{#([a-z0-9]+(?:[._-][a-z0-9]+)*)\}$")


def validate(root, mode):
    """Return local diagnostics without writing to the collection or review state."""
    if mode not in {"legacy", "strict"}:
        raise ValueError("Mode must be legacy or strict")
    issues = []

    def add(category, code, path, location, message):
        issues.append({"category": category, "code": code, "path": path,
                       "location": location, "message": message})

    inventory = bible_audit.scan(root)
    for entry in inventory["inaccessible"]:
        add("input", "unreadable", entry["path"], entry["operation"], entry["error"])
    for entry in inventory["skipped"]:
        add("input", "skipped", entry["path"], "discovery", entry["reason"])
    if not inventory["documents"]:
        add("format", "empty_collection", ".", "root", "Provide at least one Markdown document.")

    root_fd = os.open(root, bible_conflicts._DIR)
    try:
        documents = {}
        for record in inventory["documents"]:
            path = record["path"]
            try:
                data = bible_conflicts._read_source(root_fd, path)
                if hashlib.sha256(data).hexdigest() != record["sha256"]:
                    raise ValueError("Source changed during validation")
                text = data.decode("utf-8-sig")
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                add("input", "unreadable", path, "file", str(exc))
                continue
            parsed = read_metadata(text)
            documents[path] = (record, parsed, text)
            for diagnostic in (*parsed.diagnostics, *validate_metadata(parsed.metadata)):
                category = "editorial" if diagnostic.code == "unknown_field" else "format"
                add(category, diagnostic.code, path, diagnostic.location, diagnostic.remedy)
            lines = text.splitlines(keepends=True)
            start = len(lines) - len(parsed.body.splitlines(keepends=True))
            headings = _headings(lines, start)
            _, _, visible = _comment_lines_and_boundaries(lines, start)
            visible_record, _, _ = bible_audit._parse("".join(visible).encode("utf-8"), path)
            heading_lines = {index + 1 for index, _, _ in headings}
            for heading in visible_record["headings"]:
                if heading["line"] not in heading_lines:
                    add("format", "unsupported_heading", path, f"line {heading['line']}",
                        "Use an ATX heading with an explicit H2 ID.")
            h1 = [(index, title) for index, level, title in headings if level == 1]
            if len(h1) != 1 or h1[0][1] != parsed.metadata.get("title"):
                add("format", "title_heading", path, f"line {h1[0][0] + 1}" if h1 else "body",
                    "Use exactly one H1 matching the metadata title.")
            sections = []
            seen = set()
            for index, level, title in headings:
                if level != 2:
                    continue
                match = _SECTION.fullmatch(title)
                if not match:
                    add("format", "section_id", path, f"line {index + 1}", "Give each H2 a stable explicit ID.")
                    continue
                name, section_id = match.groups()
                if section_id in seen:
                    add("format", "duplicate_section_id", path, f"line {index + 1}", "Use a unique H2 ID.")
                seen.add(section_id)
                sections.append(name)
            kind = parsed.metadata.get("kind")
            required = _SECTIONS.get(kind, ()) if isinstance(kind, str) else ()
            if required:
                required = (*required, "Revision notes")
                positions = [sections.index(name) if name in sections else -1 for name in required]
                for name, position in zip(required, positions):
                    if position < 0:
                        add("format", "missing_section", path, "body", f"Add required H2: {name}.")
                    elif sections.count(name) != 1:
                        add("format", "duplicate_section", path, "body", f"Use required H2 once: {name}.")
                present = [position for position in positions if position >= 0]
                if present != sorted(present):
                    add("format", "section_order", path, "body", "Put required H2 sections in the documented order.")
            overrides = parsed.metadata.get("section_statuses")
            if isinstance(overrides, dict):
                for section_id in overrides:
                    if section_id not in seen:
                        add("format", "unknown_section_status", path, f"section_statuses.{section_id}",
                            "Point the status override to an existing H2 ID.")
            for declaration in visible_record["declarations"]:
                if declaration["source"] == "body":
                    add("editorial", "body_declaration", path, f"line {declaration['line']}",
                        "Review the governance declaration; keep it in front matter.")
            for diagnostic in visible_record["diagnostics"]:
                if diagnostic.startswith("contradictory_"):
                    add("editorial", diagnostic, path, "declarations", "Resolve contradictory declarations.")

        by_id = defaultdict(list)
        for path, (_, parsed, _) in documents.items():
            if not parsed.diagnostics and not [d for d in validate_metadata(parsed.metadata) if d.code != "unknown_field"]:
                meta = parsed.metadata
                by_id[(meta["continuity"], meta["snapshot"], meta["document_id"])].append(path)
        for (_, _, doc_id), paths in by_id.items():
            if len(paths) > 1:
                for path in paths:
                    add("format", "duplicate_document_id", path, "document_id", f"Duplicate ID {doc_id}: {', '.join(paths)}.")
        for path, (record, parsed, text) in documents.items():
            meta = parsed.metadata
            if not parsed.diagnostics and not [d for d in validate_metadata(meta) if d.code != "unknown_field"]:
                scope = (meta["continuity"], meta["snapshot"])
                for target in meta.get("links", []):
                    if len(by_id.get((*scope, target), [])) != 1:
                        add("format", "broken_reference", path, "links", f"Resolve target {target} uniquely in scope.")
                if meta["kind"] == "supplement":
                    matches = [entry[1].metadata for entry in documents.values()
                               if entry[1].metadata.get("document_id") == meta["parent_document_id"]
                               and not entry[1].diagnostics
                               and not [d for d in validate_metadata(entry[1].metadata) if d.code != "unknown_field"]]
                    scoped = [m for m in matches if m["continuity"] == meta["continuity"]
                              and m["snapshot"] == meta["snapshot"]]
                    parent = scoped[0] if len(scoped) == 1 else matches[0] if len(matches) == 1 else None
                    for diagnostic in validate_supplement_parent(meta, parent):
                        add("format", diagnostic.code, path, diagnostic.location, diagnostic.remedy)
            for link in record["unresolved_links"]:
                try:
                    target = urlsplit(link["target"])
                except ValueError:
                    add("format", "broken_markdown_link", path, f"line {link['line']}",
                        f"{link['reason']}: {link['target']}")
                    continue
                raw = unquote(target.path)
                destination = posixpath.normpath(posixpath.join(
                    "" if raw.startswith("/") else posixpath.dirname(path), raw.lstrip("/"))) if raw else path
                other = documents.get(destination)
                if (link["reason"] == "missing_anchor" and other
                        and unquote(target.fragment) in bible_conflicts._explicit_anchors(other[0], other[2])):
                    continue
                add("format", "broken_markdown_link", path, f"line {link['line']}",
                    f"{link['reason']}: {link['target']}")

        try:
            try:
                story = os.open(".story", bible_conflicts._DIR, dir_fd=root_fd)
            except FileNotFoundError:
                story = None
            try:
                if story is None:
                    facts, existing = [], []
                else:
                    facts = bible_conflicts._declarations(bible_conflicts._load(
                        story, "facts.json", {"schema_version": "1", "facts": []}))
                    existing = bible_conflicts._load_findings(story)["findings"]
                scanned, detected = bible_conflicts._scan(root, root_fd, facts, all_candidates=mode == "strict")
                if {p: entry[0]["sha256"] for p, entry in scanned.items()} != {
                        p: entry[0]["sha256"] for p, entry in documents.items()}:
                    raise ValueError("Collection changed during validation")
            finally:
                if story is not None:
                    os.close(story)
            for finding in bible_conflicts._merge(existing, detected):
                if finding["kind"] == "historical_difference":
                    continue
                stale = finding["state"] == "reviewed" and any(
                    not bible_conflicts._current(source, scanned) for source in finding["reviewed_sources"])
                if finding["state"] == "open" or stale:
                    locations = ", ".join(f"{source['path']}:{source['start']}-{source['end']}"
                                          for source in finding["sources"])
                    add("editorial", finding["kind"], finding["sources"][0]["path"], locations,
                        f"{finding['reason']}; review topic {finding['topic']}." + (" Review is stale." if stale else ""))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            add("input", "conflict_inputs", ".story", "review state", str(exc))
    finally:
        os.close(root_fd)
    return {"mode": mode, "markdown_files": inventory["markdown_files"],
            "classifications": inventory["classifications"], "issues": issues}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--mode", choices=("legacy", "strict"), required=True)
    args = parser.parse_args(argv)
    try:
        result = validate(args.root, args.mode)
    except (OSError, ValueError) as exc:
        print(f"Validation input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(issue["category"] == "input" for issue in result["issues"]):
        return 2
    return 1 if args.mode == "strict" and result["issues"] else 0


if __name__ == "__main__":
    sys.exit(main())
