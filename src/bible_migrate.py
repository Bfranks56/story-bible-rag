"""Prepare digest-bound, lossless story-bible review copies."""

import argparse
import difflib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

import yaml

from src.bible_audit import _DECLARATION, _FENCE, _HEADING, _parse
from src.bible_conflicts import _DIR, _json, _path, _read_at, _read_source
from src.bible_format import REQUIRED_FIELDS, read_metadata, validate_metadata


_SECTIONS = {
    "character": ("Identity", "Motivation", "Voice", "Behavior", "Arc", "Knowledge limits"),
    "world": ("Governance", "Rules", "Constraints", "Exceptions"),
    "institution": ("Governance", "Rules", "Constraints", "Exceptions"),
    "technology": ("Design", "Capabilities", "Limitations", "Dependencies"),
    "mobile_suit": ("Design", "Capabilities", "Limitations", "Dependencies"),
    "relationship": ("Participants", "Changes over time", "Disclosure history"),
    "dynamic": ("Participants", "Changes over time", "Disclosure history"),
    "concept": ("Definition", "Scope", "Boundaries", "Linked examples"),
    "story": ("Ordered events", "Participants", "Consequences", "Unresolved beats"),
    "arc": ("Ordered events", "Participants", "Consequences", "Unresolved beats"),
    "supplement": ("Scope", "Referenced sections"),
}
_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_SHA = re.compile(r"[a-f0-9]{64}\Z")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _spec_digest(spec):
    return _digest(json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                              allow_nan=False).encode("utf-8"))


def _json_value(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return {"yaml": yaml.safe_dump(value, allow_unicode=True).strip()}


def _comment_lines_and_boundaries(lines, start):
    comments, boundaries = set(), set()
    visible = list(lines)
    fence = None
    in_comment = False
    for index in range(start, len(lines)):
        text = lines[index].rstrip("\r\n")
        if in_comment:
            boundaries.add(index)
        if not in_comment:
            marker = _FENCE.match(text)
            if marker:
                run = marker.group(1)
                if fence is None:
                    fence = (run[0], len(run))
                elif run[0] == fence[0] and len(run) >= fence[1] and not text[marker.end():].strip():
                    fence = None
                continue
            if fence:
                continue
        offset = 0
        masked = list(text)
        while offset < len(text):
            if in_comment:
                comments.add(index)
                end = text.find("-->", offset)
                if end < 0:
                    masked[offset:] = " " * (len(text) - offset)
                    break
                masked[offset:end + 3] = " " * (end + 3 - offset)
                in_comment = False
                offset = end + 3
            else:
                opening = text.find("<!--", offset)
                if opening < 0:
                    break
                comments.add(index)
                masked[opening:opening + 4] = " " * 4
                in_comment = True
                offset = opening + 4
        if in_comment:
            comments.add(index)
        visible[index] = "".join(masked) + lines[index][len(text):]
    if in_comment:
        boundaries.add(len(lines))
    return comments, boundaries, visible


def _headings(lines, start):
    fence = None
    result = []
    _, _, visible = _comment_lines_and_boundaries(lines, start)
    for index in range(start, len(lines)):
        text = visible[index].rstrip("\r\n")
        marker = _FENCE.match(text)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif run[0] == fence[0] and len(run) >= fence[1] and not text[marker.end():].strip():
                fence = None
            continue
        if fence:
            continue
        match = _HEADING.match(text)
        if match:
            result.append((index, len(match.group(1)), match.group(2).strip()))
    return result


def _same_metadata(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_metadata(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_metadata(a, b) for a, b in zip(left, right))
    return left == right


def _fenced_boundaries(lines, start):
    fenced = set()
    fence = None
    _, _, visible = _comment_lines_and_boundaries(lines, start)
    for index in range(start, len(lines)):
        if fence:
            fenced.add(index)
        text = visible[index].rstrip("\r\n")
        marker = _FENCE.match(text)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif run[0] == fence[0] and len(run) >= fence[1] and not text[marker.end():].strip():
                fence = None
    if fence:
        fenced.add(len(lines))
    return fenced


def _validate_spec(spec):
    if not isinstance(spec, dict) or set(spec) != {"schema_version", "documents"} or spec["schema_version"] != "1":
        raise ValueError("Invalid migration specification")
    if not isinstance(spec["documents"], list) or not spec["documents"]:
        raise ValueError("Select at least one document")
    seen = set()
    for item in spec["documents"]:
        if not isinstance(item, dict) or not {"path", "sha256", "metadata"} <= item.keys() or item.keys() - {
            "path", "sha256", "metadata", "heading_ids", "insert_headings", "accept_unmapped",
            "reviewed_declarations",
        }:
            raise ValueError("Invalid document specification")
        _path(item["path"])
        if item["path"] in seen:
            raise ValueError("Duplicate output path")
        seen.add(item["path"])
        if not isinstance(item["sha256"], str) or not _SHA.fullmatch(item["sha256"]):
            raise ValueError("Invalid source digest")
        if not isinstance(item["metadata"], dict) or item["metadata"].keys() - set(REQUIRED_FIELDS) - {"parent_document_id"}:
            raise ValueError("Invalid reviewer metadata")
        if not isinstance(item.get("heading_ids", {}), dict) or not isinstance(item.get("insert_headings", []), list):
            raise ValueError("Invalid heading instructions")
        if not isinstance(item.get("accept_unmapped", False), bool):
            raise ValueError("Invalid unmapped-content decision")
        reviewed = item.get("reviewed_declarations", [])
        if (not isinstance(reviewed, list) or any(x not in ("version", "status") for x in reviewed)
                or len(reviewed) != len(set(reviewed))):
            raise ValueError("Invalid declaration review")


def _prepare(item, data):
    if _digest(data) != item["sha256"]:
        raise ValueError("Source digest changed")
    text = data.decode("utf-8")
    original_lines = text.splitlines(keepends=True)
    parsed = read_metadata(text)
    invalid = [d for d in parsed.diagnostics if d.code != "missing_front_matter"]
    if invalid:
        return {"path": item["path"], "pending": [d.code for d in invalid], "diff": "",
                "proposed_metadata": item["metadata"], "heading_changes": [], "unmapped": []}, None
    newline = "\r\n" if "\r\n" in text else "\n"
    has_header = not parsed.diagnostics
    header_end = len(text.splitlines(keepends=True)) - len(parsed.body.splitlines(keepends=True)) if has_header else 0
    metadata = dict(parsed.metadata)
    pending = []
    additions = {}
    for key, value in item["metadata"].items():
        if key in metadata and metadata[key] != value:
            pending.append(f"conflicting_metadata:{key}")
        elif key not in metadata:
            additions[key] = value
            metadata[key] = value
    for diagnostic in validate_metadata(metadata):
        if diagnostic.code != "unknown_field":
            pending.append(f"{diagnostic.code}:{diagnostic.location}")
    comment_lines, comment_boundaries, visible = _comment_lines_and_boundaries(original_lines, header_end)
    audit_text = "".join(visible)
    audit, _, _ = _parse(audit_text.encode("utf-8"), item["path"])
    for index in sorted(comment_lines):
        visible_text = visible[index].strip()
        if _HEADING.match(visible_text) or _DECLARATION.match(visible_text):
            pending.append(f"mixed_comment_structure_requires_review:{index + 1}")
    if any(h["line"] not in {i + 1 for i, _, _ in _headings(original_lines, header_end)}
           for h in audit["headings"]):
        pending.append("unsupported_heading_requires_review")
    declarations = [d for d in audit["declarations"] if d["source"] == "body"
                    and d["field"] in ("version", "document_version", "status")]
    for declaration in declarations:
        field = "version" if declaration["field"] == "document_version" else declaration["field"]
        if field not in item.get("reviewed_declarations", []) or field not in item["metadata"]:
            pending.append(f"body_declaration_requires_review:{field}")

    before = {}
    changes = []
    after_line = {}
    if not has_header:
        header = "---" + newline
        for key, value in additions.items():
            header += yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False).replace("\n", newline)
        header += "---" + newline
        before[0] = [header]
    elif additions:
        fields = "".join(yaml.safe_dump({k: v}, allow_unicode=True, sort_keys=False).replace("\n", newline)
                         for k, v in additions.items())
        before.setdefault(header_end - 1, []).append(fields)
    headings = _headings(original_lines, header_end)
    fenced = _fenced_boundaries(original_lines, header_end)
    heading_by_line = {i + 1: (i, level, title) for i, level, title in headings}
    for number, section_id in item.get("heading_ids", {}).items():
        if not isinstance(number, str) or not number.isascii() or not number.isdigit() or str(int(number)) != number:
            raise ValueError("Invalid heading line")
        line = int(number)
        if line - 1 in comment_lines:
            pending.append(f"heading_id_inside_comment:{line}")
            continue
        if line not in heading_by_line or heading_by_line[line][1] != 2 or not isinstance(section_id, str) or not _ID.fullmatch(section_id):
            raise ValueError("Invalid heading ID instruction")
        index, _, title = heading_by_line[line]
        if re.search(r"\s\{#[^}]+\}$", title):
            raise ValueError("Heading already has an ID")
        raw = original_lines[index]
        if not raw.endswith(("\n", "\r")):
            pending.append(f"heading_without_line_ending:{line}")
            continue
        after_line[index] = f" {{#{section_id}}}"
        changes.append({"line": line, "append": f" {{#{section_id}}}"})
    for insertion in item.get("insert_headings", []):
        if not isinstance(insertion, dict) or set(insertion) not in (
            {"before_line", "title", "id"}, {"before_line", "title", "level"}
        ):
            raise ValueError("Invalid heading insertion")
        line, title = insertion["before_line"], insertion["title"]
        level = insertion.get("level", 2)
        section_id = insertion.get("id")
        if (type(line) is not int or line < header_end + 1 or line > len(original_lines) + 1
                or not isinstance(title, str) or not title or len(title.splitlines()) != 1
                or title.splitlines()[0] != title
                or (level == 2 and (not isinstance(section_id, str) or not _ID.fullmatch(section_id)))
                or (level != 2 and (type(level) is not int or level != 1 or section_id is not None))):
            raise ValueError("Invalid heading insertion")
        if line == len(original_lines) + 1 and original_lines and not original_lines[-1].endswith(("\r", "\n")):
            pending.append("cannot_insert_after_unterminated_line")
            continue
        if line - 1 in fenced:
            pending.append(f"heading_insertion_inside_fence:{line}")
        if line - 1 in comment_boundaries:
            pending.append(f"heading_insertion_inside_comment:{line}")
            continue
        if line > header_end + 1 and original_lines[line - 2].strip() and (
            line > len(original_lines) or not _HEADING.match(original_lines[line - 1].rstrip("\r\n"))
        ):
            pending.append(f"heading_insertion_inside_block:{line}")
        value = (f"# {title}{newline}" if level == 1 else f"## {title} {{#{section_id}}}{newline}")
        before.setdefault(line - 1, []).append(value)
        changes.append({"before_line": line, "insert": value.rstrip("\r\n")})

    result_lines, mapping = [], []
    for index in range(len(original_lines) + 1):
        for addition in before.get(index, []):
            result_lines.extend(addition.splitlines(keepends=True))
        if index < len(original_lines):
            raw = original_lines[index]
            ending = "\r\n" if raw.endswith("\r\n") else raw[-1:] if raw.endswith(("\n", "\r")) else ""
            transformed = raw[:-len(ending)] + after_line[index] + ending if index in after_line else raw
            result_lines.append(transformed)
            mapping.append({"original": index + 1, "staged": len(result_lines)})
    output = "".join(result_lines)
    reread = read_metadata(output)
    if reread.diagnostics:
        pending.append("emitted_front_matter_invalid")
    elif not _same_metadata(reread.metadata, metadata):
        pending.append("emitted_metadata_mismatch")
    else:
        for diagnostic in validate_metadata(reread.metadata):
            if diagnostic.code != "unknown_field":
                pending.append(f"emitted_{diagnostic.code}:{diagnostic.location}")
    out_lines = output.splitlines(keepends=True)
    out_start = len(out_lines) - len(reread.body.splitlines(keepends=True))
    out_headings = _headings(out_lines, out_start)
    h1 = [title for _, level, title in out_headings if level == 1]
    if h1 != [metadata.get("title")] or not out_headings or out_headings[0][1] != 1:
        pending.append("title_heading_requires_review")
    h2 = [title for _, level, title in out_headings if level == 2]
    names = [re.sub(r"\s+\{#[^}]+\}$", "", title) for title in h2]
    expected = (*_SECTIONS.get(metadata.get("kind"), ()), "Revision notes")
    relevant = [name for name in names if name in expected]
    if tuple(relevant) != expected:
        pending.append("required_headings_missing_or_out_of_order")
    ids = []
    for title in h2:
        found = re.search(r"\s+\{#([a-z0-9]+(?:[._-][a-z0-9]+)*)\}$", title)
        if not found:
            pending.append("heading_id_requires_review")
        else:
            ids.append(found.group(1))
    if len(ids) != len(set(ids)):
        pending.append("duplicate_heading_id")
    unmapped = []
    for position, (i, level, title) in enumerate(headings):
        if level == 2 and re.sub(r"\s+\{#[^}]+\}$", "", title) not in expected:
            end = next((other for other, next_level, _ in headings[position + 1:] if next_level <= 2),
                       len(original_lines))
            unmapped.append({"start": i + 1, "end": end, "heading": title})
    unmapped.extend({"field": d.location} for d in validate_metadata(metadata) if d.code == "unknown_field")
    first_h2 = next((i for i, level, _ in headings if level == 2), len(original_lines))
    heading_lines = {i for i, _, _ in headings}
    preamble = [i + 1 for i in range(header_end, first_h2)
                if i not in heading_lines and original_lines[i].strip()]
    if preamble:
        unmapped.append({"preamble": {"start": preamble[0], "end": preamble[-1]}})
    if unmapped and not item.get("accept_unmapped", False):
        pending.append("unmapped_content_requires_review")
    diff = "".join(difflib.unified_diff(text.splitlines(keepends=True), output.splitlines(keepends=True),
                                        fromfile=item["path"], tofile=f"staged/{item['path']}"))
    report = {"path": item["path"], "source_sha256": item["sha256"], "proposed_metadata": _json_value(metadata),
              "heading_changes": changes, "unmapped": unmapped, "body_declarations": declarations,
              "pending": sorted(set(pending)), "diff": diff}
    return report, {"bytes": output.encode("utf-8"), "mapping": mapping, "before": before, "after_line": after_line}


def _verify(data, prepared):
    """Verify all source lines occur once, in order, with only declared insertions."""
    lines = data.decode("utf-8").splitlines(keepends=True)
    actual = prepared["bytes"].decode("utf-8").splitlines(keepends=True)
    rebuilt = []
    mapping = []
    for i in range(len(lines) + 1):
        for inserted in prepared["before"].get(i, []):
            rebuilt.extend(inserted.splitlines(keepends=True))
        if i < len(lines):
            line = lines[i]
            suffix = prepared["after_line"].get(i, "")
            ending = "\r\n" if line.endswith("\r\n") else line[-1:] if line.endswith(("\n", "\r")) else ""
            rebuilt.append(line[:-len(ending)] + suffix + ending if suffix and ending else line)
            mapping.append({"original": i + 1, "staged": len(rebuilt)})
    if actual != rebuilt or mapping != prepared["mapping"]:
        raise ValueError("Unexplained difference or lost source content")


def _prepare_batch(root_fd, spec):
    _validate_spec(spec)
    result = []
    for item in spec["documents"]:
        data = _read_source(root_fd, item["path"])
        report, prepared = _prepare(item, data)
        if prepared:
            _verify(data, prepared)
        result.append((item, data, report, prepared))
    return result


def dry_run(root, spec):
    root_fd = os.open(root, _DIR)
    try:
        return [report for _, _, report, _ in _prepare_batch(root_fd, spec)]
    finally:
        os.close(root_fd)


def _directory(parent, name):
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    return os.open(name, _DIR, dir_fd=parent)


def _create_file(parent, name, data):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def _read_spec(root_fd, path):
    if not isinstance(path, str) or not path.startswith(".story/"):
        raise ValueError("Specification must be inside .story")
    story = os.open(".story", _DIR, dir_fd=root_fd)
    try:
        return _read_source(story, path[len(".story/"):])
    finally:
        os.close(story)


def stage(root, run_id, spec, expected_spec_sha256):
    if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
        raise ValueError("Invalid run ID")
    if not isinstance(expected_spec_sha256, str) or _spec_digest(spec) != expected_spec_sha256:
        raise ValueError("Reviewer specification changed")
    root_fd = os.open(root, _DIR)
    opened = []
    try:
        batch = _prepare_batch(root_fd, spec)
        if any(report["pending"] or prepared is None for _, _, report, prepared in batch):
            raise ValueError("Documents remain pending")
        story = _directory(root_fd, ".story")
        opened.append(story)
        staging = _directory(story, "staging")
        opened.append(staging)
        os.mkdir(run_id, 0o700, dir_fd=staging)
        run = os.open(run_id, _DIR, dir_fd=staging)
        opened.append(run)
        files = _directory(run, "files")
        opened.append(files)
        records = []
        for item, data, report, prepared in batch:
            if _read_source(root_fd, item["path"]) != data:
                raise ValueError("Source changed during staging")
            _verify(data, prepared)
            parts = _path(item["path"])
            directory = os.dup(files)
            try:
                for part in parts[:-1]:
                    child = _directory(directory, part)
                    os.close(directory)
                    directory = child
                _create_file(directory, parts[-1], prepared["bytes"])
            finally:
                os.close(directory)
            records.append({"old_path": item["path"], "new_path": f"files/{item['path']}",
                            "source_sha256": _digest(data), "staged_sha256": _digest(prepared["bytes"]),
                            "line_mapping": prepared["mapping"]})
        for item, data, _, _ in batch:
            if _read_source(root_fd, item["path"]) != data:
                raise ValueError("Source changed during staging")
        for item, data, _, prepared in batch:
            written = _read_source(files, item["path"])
            if written != prepared["bytes"]:
                raise ValueError("Staged copy differs from verified output")
            _verify(data, prepared)
        manifest = {"schema_version": "1", "state": "complete", "spec_sha256": expected_spec_sha256,
                    "documents": records}
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
        _create_file(run, ".manifest.tmp", manifest_bytes)
        if _read_at(run, ".manifest.tmp") != manifest_bytes:
            raise ValueError("Incomplete manifest")
        os.link(".manifest.tmp", "manifest.json", src_dir_fd=run, dst_dir_fd=run, follow_symlinks=False)
        try:
            os.unlink(".manifest.tmp", dir_fd=run)
        except OSError:
            print("Migration completed, but its temporary manifest could not be removed.", file=sys.stderr)
        return manifest
    finally:
        for fd in reversed(opened):
            os.close(fd)
        os.close(root_fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    dry = commands.add_parser("dry-run")
    dry.add_argument("spec", help="Root-relative JSON specification under .story")
    staged = commands.add_parser("stage")
    staged.add_argument("spec", help="Root-relative JSON specification under .story")
    staged.add_argument("--run-id", required=True)
    staged.add_argument("--spec-sha256", required=True, help="Specification digest from dry-run")
    args = parser.parse_args(argv)
    try:
        root_fd = os.open(args.root, _DIR)
        try:
            spec = _json(_read_spec(root_fd, args.spec))
        finally:
            os.close(root_fd)
        if args.command == "dry-run":
            print(json.dumps({"spec_sha256": _spec_digest(spec), "documents": dry_run(args.root, spec)},
                             ensure_ascii=False, indent=2))
        else:
            result = stage(args.root, args.run_id, spec, args.spec_sha256)
            print(json.dumps({"state": result["state"], "documents": len(result["documents"])}))
        return 0
    except (OSError, ValueError, UnicodeError) as exc:
        print(f"Migration failed: {type(exc).__name__}. Check private inputs and permissions.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
