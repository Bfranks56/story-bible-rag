"""Read-only inventory of a private Markdown collection."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import sys
from urllib.parse import unquote, urlsplit

import yaml


_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_DECLARATION = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?(document[ _-]+version|version|status)"
    r"(?:\*\*)?\s*:\s*(?:\*\*)?\s*(.*?)\s*(?:\*\*)?\s*$",
    re.IGNORECASE,
)
_VERSION_REFERENCE = re.compile(r"\b(?:v(?:ersion)?\.?\s*)\d+(?:\.\d+)*\b", re.I)
_REFERENCE_DEF = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*(<[^>]*>|\S+)")
_REFERENCE_LINK = re.compile(r"!?\[([^\]]+)\]\[([^\]]*)\]")
_SHORTCUT_LINK = re.compile(r"!?\[([^\]]+)\](?![\[(])")
_INLINE_CODE = re.compile(r"(`+).*?\1")
_MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".mkdn"}
_CATEGORIES = (
    "active_candidates", "supplements", "historical_copies", "drafts",
    "exercises", "scripts", "unclassified",
)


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


def _classify(path):
    parts = [part.lower() for part in PurePosixPath(path).parts]
    tokens = set(re.findall(r"[a-z0-9]+", " ".join(parts)))
    for words, category in (
        ({"archive", "archives", "archived", "historical", "history", "superseded", "old"}, "historical_copies"),
        ({"draft", "drafts"}, "drafts"),
        ({"exercise", "exercises"}, "exercises"),
        ({"script", "scripts", "screenplay", "screenplays"}, "scripts"),
        ({"supplement", "supplements", "supplemental"}, "supplements"),
    ):
        if tokens & words:
            return category
    if parts[0] in {"characters", "character", "world", "story"}:
        return "active_candidates"
    return "unclassified"


def _front_matter(lines):
    if not lines or lines[0].strip() != "---":
        return [], [], 0, []
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."}), None)
    if end is None:
        return [], [], len(lines), ["unterminated_front_matter"]
    try:
        node = yaml.compose("\n".join(lines[1:end]), Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return [], [], end + 1, ["malformed_front_matter"]
    if not isinstance(node, yaml.MappingNode):
        return [], [], end + 1, ["front_matter_not_mapping"]
    keys, declarations, diagnostics = [], [], []
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode):
            diagnostics.append("non_scalar_front_matter_key")
            continue
        name = key.value
        keys.append(name)
        if keys.count(name) > 1:
            diagnostics.append("duplicate_front_matter_key")
        if name.casefold().replace("-", "_") in {"title", "version", "document_version", "status"}:
            if isinstance(value, yaml.ScalarNode):
                declarations.append({"field": name, "value": value.value, "line": key.start_mark.line + 2, "source": "front_matter"})
            else:
                diagnostics.append("non_scalar_declaration")
    return keys, declarations, end + 1, diagnostics


def _slug(title):
    title = re.sub(r"[^\w\s-]", "", title.lower())
    return re.sub(r"\s+", "-", title.strip())


def _inline_links(line):
    """Find inline destinations while respecting nested brackets and parentheses."""
    def closing(start, opening, closing_char):
        depth = 1
        escaped = False
        for index in range(start + 1, len(line)):
            char = line[index]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == opening:
                depth += 1
            elif char == closing_char:
                depth -= 1
                if not depth:
                    return index
        return None

    index = 0
    while index < len(line):
        if line[index] != "[" or (index and line[index - 1] == "\\"):
            index += 1
            continue
        end_label = closing(index, "[", "]")
        if end_label is None:
            break
        if end_label + 1 < len(line) and line[end_label + 1] == "(":
            end_link = closing(end_label + 1, "(", ")")
            if end_link is not None:
                content = line[end_label + 2:end_link].strip()
                if content.startswith("<") and ">" in content:
                    target = content[1:content.index(">")]
                else:
                    target = re.split(r"(?<!\\)\s+", content, maxsplit=1)[0]
                target = re.sub(r"\\([\\()\s])", r"\1", target)
                yield index, end_link + 1, target
                index = end_link + 1
                continue
        index = end_label + 1


def _parse(data, path, *, comment_aware=False):
    record = {
        "path": path, "classification": _classify(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "front_matter_keys": [], "declarations": [], "version_references": [],
        "headings": [], "repeated_headings": [], "missing_title": True,
        "unresolved_links": [], "diagnostics": [],
    }
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        record["diagnostics"].append("invalid_utf8")
        return record, [], set()
    lines = text.splitlines()
    keys, declarations, start, diagnostics = _front_matter(lines)
    if comment_aware:
        _, _, lines = _comment_lines_and_boundaries(lines, start)
    record["front_matter_keys"] = keys
    record["declarations"] = declarations
    record["diagnostics"] = diagnostics
    body = []
    fence = None
    for index in range(start, len(lines)):
        line = lines[index]
        marker = _FENCE.match(line)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif run[0] == fence[0] and len(run) >= fence[1] and not line[marker.end():].strip():
                fence = None
            continue
        if fence:
            continue
        body.append((index + 1, _INLINE_CODE.sub("", line)))
        heading = _HEADING.match(line)
        if heading:
            record["headings"].append({"level": len(heading.group(1)), "title": heading.group(2).strip(), "line": index + 1})
        elif index > start and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line) and lines[index - 1].strip():
            record["headings"].append({"level": 1 if "=" in line else 2, "title": lines[index - 1].strip(), "line": index})
        declaration = _DECLARATION.match(line)
        if declaration:
            record["declarations"].append({
                "field": declaration.group(1).lower().replace(" ", "_").replace("-", "_"),
                "value": declaration.group(2).strip().rstrip("*").strip(),
                "line": index + 1, "source": "body",
            })
        else:
            for match in _VERSION_REFERENCE.finditer(line):
                record["version_references"].append({"value": match.group(), "line": index + 1})
    record["missing_title"] = not (
        any(d["field"].casefold() == "title" and d["value"].strip() for d in declarations)
        or any(h["level"] == 1 and h["title"] for h in record["headings"])
    )
    counts = Counter(h["title"].casefold() for h in record["headings"])
    record["repeated_headings"] = [
        {"title": h["title"], "line": h["line"], "level": h["level"]}
        for h in record["headings"] if counts[h["title"].casefold()] > 1
    ]
    for field in ("version", "status"):
        values = {
            d["value"].strip().casefold() for d in record["declarations"]
            if d["field"].casefold().replace("-", "_") in ({field, "document_version"} if field == "version" else {field})
            and d["value"].strip()
        }
        if len(values) > 1:
            record["diagnostics"].append(f"contradictory_{field}_declarations")
    anchors = set()
    anchor_counts = Counter()
    for heading in record["headings"]:
        slug = _slug(heading["title"])
        count = anchor_counts[slug]
        anchors.add(f"{slug}-{count}" if count else slug)
        anchor_counts[slug] += 1
        if comment_aware:
            explicit = re.search(r"\s\{#([a-z0-9._-]+)\}$", heading["title"])
            if explicit:
                anchors.add(explicit.group(1))
    return record, body, anchors


def _unresolved(path, body, files, anchors, unreadable):
    definitions = {}
    for _, line in body:
        match = _REFERENCE_DEF.match(line)
        if match:
            definitions[" ".join(match.group(1).casefold().split())] = match.group(2).strip("<>")
    links = []
    paragraphs = []
    paragraph = []
    for number, line in body:
        if not line.strip() or (paragraph and number != paragraph[-1][0] + 1):
            if paragraph:
                paragraphs.append(paragraph)
                paragraph = []
        if line.strip() and not _REFERENCE_DEF.match(line):
            paragraph.append((number, line))
        elif paragraph:
            paragraphs.append(paragraph)
            paragraph = []
    if paragraph:
        paragraphs.append(paragraph)
    for paragraph in paragraphs:
        text = "\n".join(line for _, line in paragraph)
        for start, end, target in _inline_links(text):
            if "\n" in text[start:end]:
                links.append((paragraph[0][0] + text[:start].count("\n"), target))
    for number, line in body:
        if _REFERENCE_DEF.match(line):
            continue
        inline = list(_inline_links(line))
        for _, _, target in inline:
            links.append((number, target))
        for match in _REFERENCE_LINK.finditer(line):
            label = " ".join((match.group(2) or match.group(1)).casefold().split())
            if label not in definitions:
                yield {"line": number, "target": label, "reason": "missing_reference_definition"}
            else:
                links.append((number, definitions[label]))
        shortcut_text = line
        for start, end, _ in reversed(inline):
            shortcut_text = shortcut_text[:start] + shortcut_text[end:]
        shortcut_text = _REFERENCE_LINK.sub("", shortcut_text)
        for match in _SHORTCUT_LINK.finditer(shortcut_text):
            label = " ".join(match.group(1).casefold().split())
            if label in definitions:
                links.append((number, definitions[label]))
    for number, target in links:
        try:
            parsed = urlsplit(target)
        except ValueError:
            yield {"line": number, "target": target, "reason": "malformed_link"}
            continue
        if parsed.scheme or parsed.netloc:
            continue
        raw_path = unquote(parsed.path)
        destination = posixpath.normpath(
            posixpath.join("" if raw_path.startswith("/") else posixpath.dirname(path), raw_path.lstrip("/"))
        ) if raw_path else path
        if destination == ".." or destination.startswith("../"):
            reason = "outside_root"
        elif any(destination == item or destination.startswith(item + "/") for item in unreadable):
            reason = "inaccessible_target"
        elif destination not in files:
            reason = "missing_target"
        elif parsed.fragment and destination in anchors and unquote(parsed.fragment) not in anchors[destination]:
            reason = "missing_anchor"
        else:
            continue
        yield {"line": number, "target": target, "reason": reason}


def scan(root, *, comment_aware=False):
    """Return deterministic inventory records without changing the collection."""
    root_fd = os.open(root, _DIRECTORY_FLAGS)
    records, bodies, anchors, inaccessible, skipped, files = [], {}, {}, [], [], set()
    unverified_markdown_candidates = 0

    def walk(directory_fd, prefix):
        nonlocal unverified_markdown_candidates
        try:
            with os.scandir(directory_fd) as entries:
                names = sorted(entry.name for entry in entries)
        except OSError as exc:
            inaccessible.append({"path": prefix or ".", "operation": "list", "error": exc.strerror})
            return
        for name in names:
            path = f"{prefix}/{name}" if prefix else name
            if name == ".story":
                continue
            try:
                info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except OSError as exc:
                inaccessible.append({"path": path, "operation": "inspect", "error": exc.strerror or str(exc)})
                if PurePosixPath(name).suffix.lower() in _MARKDOWN_SUFFIXES:
                    unverified_markdown_candidates += 1
                continue
            try:
                if stat.S_ISLNK(info.st_mode):
                    skipped.append({"path": path, "reason": "symlink"})
                elif stat.S_ISDIR(info.st_mode):
                    child = os.open(name, _DIRECTORY_FLAGS, dir_fd=directory_fd)
                    try:
                        walk(child, path)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(info.st_mode):
                    files.add(path)
                    if PurePosixPath(name).suffix.lower() in _MARKDOWN_SUFFIXES:
                        try:
                            fd = os.open(name, _FILE_FLAGS, dir_fd=directory_fd)
                            with os.fdopen(fd, "rb") as stream:
                                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                                    raise OSError("not a regular file")
                                data = stream.read()
                            record, body, heading_anchors = _parse(data, path, comment_aware=comment_aware)
                            records.append(record)
                            bodies[path], anchors[path] = body, heading_anchors
                        except OSError as exc:
                            inaccessible.append({"path": path, "operation": "read", "error": exc.strerror or str(exc)})
                else:
                    skipped.append({"path": path, "reason": "not_regular"})
            except OSError as exc:
                inaccessible.append({"path": path, "operation": "inspect", "error": exc.strerror or str(exc)})

    try:
        walk(root_fd, "")
    finally:
        os.close(root_fd)
    records.sort(key=lambda item: item["path"])
    unreadable = {item["path"] for item in inaccessible}
    for record in records:
        record["unresolved_links"] = sorted(
            _unresolved(record["path"], bodies[record["path"]], files, anchors, unreadable),
            key=lambda item: item["line"],
        )
    counts = Counter(record["classification"] for record in records)
    return {
        "markdown_files": len(records) + sum(
            item["operation"] == "read" and PurePosixPath(item["path"]).suffix.lower() in _MARKDOWN_SUFFIXES
            for item in inaccessible
        ) + unverified_markdown_candidates,
        "unverified_markdown_candidates": unverified_markdown_candidates,
        "classifications": {category: counts[category] for category in _CATEGORIES},
        "documents": records,
        "inaccessible": sorted(inaccessible, key=lambda item: (item["path"], item["operation"])),
        "skipped": sorted(skipped, key=lambda item: item["path"]),
    }


def _write_report(root, name, report):
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("report name must be a single filename")
    root_fd = os.open(root, _DIRECTORY_FLAGS)
    current = root_fd
    try:
        for component in (".story", "reports"):
            try:
                os.mkdir(component, 0o700, dir_fd=current)
            except FileExistsError:
                pass
            child = os.open(component, _DIRECTORY_FLAGS, dir_fd=current)
            if current != root_fd:
                os.close(current)
            current = child
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=current)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
            output.write("\n")
    finally:
        if current != root_fd:
            os.close(current)
        os.close(root_fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", metavar="NAME")
    args = parser.parse_args(argv)
    try:
        result = scan(args.root)
        if args.report is not None:
            _write_report(args.root, args.report, result)
    except (OSError, ValueError) as exc:
        print(f"Audit failed: {exc}", file=sys.stderr)
        return 1
    summary = {
        "markdown_files": result["markdown_files"],
        "unverified_markdown_candidates": result["unverified_markdown_candidates"],
        "classifications": result["classifications"],
        "inaccessible_paths": len(result["inaccessible"]),
        "skipped_paths": len(result["skipped"]),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
