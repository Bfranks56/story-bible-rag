"""Private, conservative conflict review; this module does not grant authority."""

import argparse
from collections import defaultdict
from contextlib import contextmanager
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from urllib.parse import unquote, urlsplit
import uuid

from src import bible_audit
from src.bible_format import read_metadata, validate_metadata


_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ACTIVE = {"DRAFT", "OPEN", "ELEVATED", "LOCKED"}
_HISTORICAL = {"SUPERSEDED", "REJECTED"}
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_FACTS = "facts.json"
_FINDINGS = "conflicts.json"


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("Invalid relative source path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in {"", ".", "..", ".story"} for p in value.split("/")):
        raise ValueError("Invalid relative source path")
    return path.parts


def _read_at(directory, name):
    fd = os.open(name, _READ, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular file")
        return stream.read()


def _read_source(root_fd, path):
    parts = _path(path)
    directory = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, _DIR, dir_fd=directory)
            os.close(directory)
            directory = child
        return _read_at(directory, parts[-1])
    finally:
        os.close(directory)


def _json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    return json.loads(data, object_pairs_hook=unique)


def _object(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Invalid record fields")


def _source(value):
    _object(value, ("path", "sha256", "start", "end"))
    _path(value["path"])
    if not isinstance(value["sha256"], str) or not _SHA.fullmatch(value["sha256"]):
        raise ValueError("Invalid source digest")
    if (type(value["start"]) is not int or type(value["end"]) is not int
            or value["start"] < 1 or value["end"] < value["start"]):
        raise ValueError("Invalid source range")


def _declarations(data):
    _object(data, ("schema_version", "facts"))
    if data["schema_version"] != "1" or not isinstance(data["facts"], list):
        raise ValueError("Invalid facts schema")
    for fact in data["facts"]:
        _object(fact, ("fact_key", "document_id", "continuity", "snapshot", "source", "role"), ("value",))
        if not all(_id(fact[k]) for k in ("fact_key", "document_id", "continuity", "snapshot")):
            raise ValueError("Invalid fact identifier")
        _source(fact["source"])
        if not isinstance(fact["role"], str) or fact["role"] not in {"owner", "reference"}:
            raise ValueError("Invalid fact role")
        if "value" in fact:
            value = fact["value"]
            _object(value, ("domain", "item"))
            if not _id(value["domain"]) or not _id(value["item"]) or fact["role"] != "owner":
                raise ValueError("Invalid comparable fact value")
    return data["facts"]


def _finding_id(kind, scope, keys, sources, reason, basis, topic=None):
    identity = [kind, scope, sorted(keys), sources, reason, basis]
    if topic is not None:
        identity.append(topic)
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _basis(*records):
    encoded = sorted(json.dumps(record, sort_keys=True, ensure_ascii=False) for record in records)
    return hashlib.sha256(json.dumps(encoded, ensure_ascii=False).encode()).hexdigest()


def _finding(kind, scope, keys, sources, reason, topic, origin="automatic", basis=None):
    sources = sorted(sources, key=lambda x: (x["path"], x["start"], x["end"], x["sha256"]))
    keys = sorted(set(keys))
    result = {
        "kind": kind, "scope": scope, "fact_keys": keys, "sources": sources,
        "reason": reason, "topic": topic, "origin": origin, "basis": basis,
        "state": "open", "decision_ref": None, "reviewed_sources": None, "decision_history": [],
    }
    result["id"] = _finding_id(kind, scope, keys, sources, reason, basis, topic)
    return result


def _validate_findings(data):
    _object(data, ("schema_version", "findings", "scan_state"))
    if data["schema_version"] != "1" or not isinstance(data["findings"], list):
        raise ValueError("Invalid findings schema")
    scan_state = data["scan_state"]
    if scan_state is not None:
        _object(scan_state, ("facts_sha256", "sources"))
        digest = scan_state["facts_sha256"]
        if digest is not None and (not isinstance(digest, str) or not _SHA.fullmatch(digest)):
            raise ValueError("Invalid facts digest")
        if not isinstance(scan_state["sources"], dict):
            raise ValueError("Invalid scan sources")
        for path, digest in scan_state["sources"].items():
            _path(path)
            if not isinstance(digest, str) or not _SHA.fullmatch(digest):
                raise ValueError("Invalid scan source digest")
    ids = set()
    for item in data["findings"]:
        _object(item, ("id", "kind", "scope", "fact_keys", "sources", "reason",
                       "topic", "origin", "basis", "state", "decision_ref", "reviewed_sources", "decision_history"))
        if (not isinstance(item["id"], str) or not _SHA.fullmatch(item["id"])
                or item["id"] in ids):
            raise ValueError("Invalid finding ID")
        ids.add(item["id"])
        _object(item["scope"], (), ("continuity", "snapshot"))
        if not all(_id(v) for v in item["scope"].values()):
            raise ValueError("Invalid finding scope")
        if not isinstance(item["fact_keys"], list) or not all(_id(k) for k in item["fact_keys"]):
            raise ValueError("Invalid finding keys")
        if item["basis"] is not None and (not isinstance(item["basis"], str) or not _SHA.fullmatch(item["basis"])):
            raise ValueError("Invalid declaration basis")
        if not isinstance(item["sources"], list) or not 1 <= len(item["sources"]) <= 2:
            raise ValueError("Invalid finding sources")
        for source in item["sources"]:
            _source(source)
        if (not isinstance(item["state"], str) or item["state"] not in {"open", "reviewed"}
                or not isinstance(item["origin"], str) or item["origin"] not in {"manual", "automatic"}
                or not all(isinstance(item[k], str) and item[k].strip() for k in ("kind", "reason", "topic"))):
            raise ValueError("Invalid finding")
        if item["state"] == "open" and item["decision_ref"] is not None:
            raise ValueError("Open finding cannot have a decision")
        if item["state"] == "reviewed" and not _id(item["decision_ref"]):
            raise ValueError("Reviewed finding requires a ledger decision reference")
        if (not isinstance(item["decision_history"], list)
                or not all(_id(ref) for ref in item["decision_history"])):
            raise ValueError("Invalid decision history")
        reviewed = item["reviewed_sources"]
        if item["state"] == "open" and reviewed is not None:
            raise ValueError("Open finding cannot have reviewed sources")
        if item["state"] == "reviewed":
            if not isinstance(reviewed, list) or len(reviewed) != len(item["sources"]):
                raise ValueError("Reviewed finding requires reviewed sources")
            for source in reviewed:
                _source(source)
            if sorted(s["path"] for s in reviewed) != sorted(s["path"] for s in item["sources"]):
                raise ValueError("Reviewed sources must identify the original paths")
        identity = (item["kind"], item["scope"], item["fact_keys"], item["sources"],
                    item["reason"], item["basis"])
        if item["id"] not in {_finding_id(*identity), _finding_id(*identity, item["topic"])}:
            raise ValueError("Finding identity does not match its contents")
    return data["findings"]


@contextmanager
def _workspace(root):
    root_fd = os.open(root, _DIR)
    story = lock = None
    try:
        try:
            os.mkdir(".story", 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        story = os.open(".story", _DIR, dir_fd=root_fd)
        lock = os.open(".conflicts.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=story)
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise ValueError("Invalid lock file")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield root_fd, story
    finally:
        if lock is not None:
            os.close(lock)
        if story is not None:
            os.close(story)
        os.close(root_fd)


def _load(story, name, default):
    try:
        return _json(_read_at(story, name))
    except FileNotFoundError:
        return default


def _load_findings(story):
    data = _load(story, _FINDINGS, {"schema_version": "1", "findings": [], "scan_state": None})
    _validate_findings(data)
    return data


def _save(story, name, value):
    temporary = f".conflicts-{uuid.uuid4().hex}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=story)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, name, src_dir_fd=story, dst_dir_fd=story)
    finally:
        try:
            os.unlink(temporary, dir_fd=story)
        except FileNotFoundError:
            pass


def _location(path, digest, start, end=None):
    return {"path": path, "sha256": digest, "start": start, "end": start if end is None else end}


def _documents(root, root_fd):
    inventory = bible_audit.scan(root)
    if inventory["inaccessible"]:
        raise ValueError("Collection contains inaccessible paths")
    documents = {}
    for record in inventory["documents"]:
        data = _read_source(root_fd, record["path"])
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("Source changed during scan")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            documents[record["path"]] = (record, None, None)
            continue
        parsed = read_metadata(text)
        documents[record["path"]] = (record, parsed, text)
    return documents


def _scope(parsed):
    if parsed is None or parsed.diagnostics:
        return {}
    return {k: parsed.metadata[k] for k in ("continuity", "snapshot") if _id(parsed.metadata.get(k))}


def _paragraphs(text):
    parsed = read_metadata(text)
    start = len(text.splitlines()) - len(parsed.body.splitlines()) + 1
    lines = parsed.body.splitlines()
    fence = None
    paragraph = []
    for number, line in enumerate(lines + [""], start):
        marker = bible_audit._FENCE.match(line)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif run[0] == fence[0] and len(run) >= fence[1] and not line[marker.end():].strip():
                fence = None
            line = ""
        if fence or not line.strip() or line.lstrip().startswith(("#", "<!--", "|", ">", "-", "*", "[")):
            if paragraph:
                content = " ".join(x[1].strip() for x in paragraph)
                if len(content) >= 40 and len(content.split()) >= 8 and not re.search(r"<[^>]+>", content):
                    yield paragraph[0][0], paragraph[-1][0], " ".join(content.casefold().split())
                paragraph = []
        else:
            paragraph.append((number, line))


def _current(source, documents):
    entry = documents.get(source["path"])
    if entry is None or entry[2] is None or entry[0]["sha256"] != source["sha256"]:
        return False
    return source["end"] <= len(entry[2].splitlines())


def _explicit_anchors(record, text):
    """Use audit-parsed headings while excluding Markdown comments."""
    headings = {heading["line"] for heading in record["headings"]}
    anchors = set()
    fence = None
    in_comment = False
    lines = text.splitlines()
    body = read_metadata(text).body.splitlines()
    for number, line in enumerate(body, len(lines) - len(body) + 1):
        if fence:
            marker = bible_audit._FENCE.match(line)
            if marker:
                run = marker.group(1)
                if run[0] == fence[0] and len(run) >= fence[1] and not line[marker.end():].strip():
                    fence = None
            continue
        visible = ""
        remaining = line
        while remaining:
            if in_comment:
                end = remaining.find("-->")
                if end < 0:
                    break
                in_comment = False
                remaining = remaining[end + 3:]
            else:
                start = remaining.find("<!--")
                if start < 0:
                    visible += remaining
                    break
                visible += remaining[:start]
                remaining = remaining[start + 4:]
                in_comment = True
        marker = bible_audit._FENCE.match(visible)
        if marker:
            run = marker.group(1)
            fence = (run[0], len(run))
        elif number in headings:
            match = re.search(r"\{#([a-z0-9._-]+)\}\s*(?:#+\s*)?$", visible)
            if match:
                anchors.add(match.group(1))
    return anchors


def _fact_status(source, parsed, text):
    """Apply explicit H2 status overrides to a declaration's entire range."""
    lines = text.splitlines()
    body_start = len(lines) - len(parsed.body.splitlines()) + 1
    if source["start"] < body_start:
        raise ValueError("Fact range must be in the Markdown body")
    current = None
    fence = None
    for number, line in enumerate(lines[body_start - 1:source["end"]], body_start):
        marker = bible_audit._FENCE.match(line)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif run[0] == fence[0] and len(run) >= fence[1] and not line[marker.end():].strip():
                fence = None
            continue
        if fence:
            continue
        heading = re.match(r"^ {0,3}##\s+.*?\s+\{#([a-z0-9._-]+)\}\s*$", line)
        if re.match(r"^ {0,3}##\s+", line):
            if source["start"] <= number <= source["end"]:
                raise ValueError("Fact range must not cross a section heading")
            current = heading.group(1) if heading else None
        elif re.match(r"^ {0,3}#{1,2}\s+", line) and source["start"] <= number <= source["end"]:
            raise ValueError("Fact range must not cross a section heading")
    overrides = parsed.metadata.get("section_statuses", {})
    if overrides and current is None:
        raise ValueError("Fact range has no identifiable section")
    return overrides.get(current, parsed.metadata["status"])


def _scan(root, root_fd, facts, *, all_candidates=False):
    documents = _documents(root, root_fd)
    findings = []
    active = {}
    historical = {}
    for path, (record, parsed, text) in documents.items():
        scope = _scope(parsed)
        if not all_candidates and record["classification"] not in {"active_candidates", "supplements", "historical_copies"}:
            continue
        if parsed is None or parsed.diagnostics:
            findings.append(_finding("unknown_scope", scope, [], [_location(path, record["sha256"], 1)],
                                     "Metadata or scope is incomplete or invalid", "unresolved"))
            continue
        metadata = parsed.metadata
        invalid = [d for d in validate_metadata(metadata) if d.code != "unknown_field"]
        invalid.extend(d for d in record["diagnostics"] if d.startswith("contradictory_"))
        if invalid or len(scope) != 2:
            if text is not None:
                findings.append(_finding("unknown_scope", scope, [], [_location(path, record["sha256"], 1)],
                                         "Metadata or scope is incomplete or invalid", "unresolved"))
            continue
        if metadata["status"] in _HISTORICAL or (not all_candidates and record["classification"] == "historical_copies"):
            historical[path] = (record, parsed, text)
        elif metadata["status"] in _ACTIVE:
            active[path] = (record, parsed, text)

    groups = defaultdict(list)
    passages = defaultdict(list)
    aliases = defaultdict(list)
    for path, (record, parsed, text) in active.items():
        meta = parsed.metadata
        scope = (meta["continuity"], meta["snapshot"])
        loc = _location(path, record["sha256"], 1)
        document_loc = _location(path, record["sha256"], 1, max(1, len(text.splitlines())))
        groups[(*scope, meta["document_id"])].append(document_loc)
        for alias in meta.get("aliases", []):
            aliases[(*scope, alias["id"])].append((meta["document_id"], loc))
            aliases[(*scope, "name:" + alias["name"].casefold())].append((meta["document_id"], loc))
        for start, end, passage in _paragraphs(text):
            passage_loc = _location(path, record["sha256"], start, end)
            try:
                status = _fact_status(passage_loc, parsed, text)
            except ValueError:
                findings.append(_finding("unknown_scope", {"continuity": scope[0], "snapshot": scope[1]},
                                         [], [passage_loc], "Section status cannot be established", "unresolved"))
                continue
            if status in _ACTIVE:
                passages[(*scope, passage)].append(passage_loc)

    def pairs(items):
        for index, left in enumerate(items):
            for right in items[index + 1:]:
                if left != right:
                    yield [left, right]

    for (continuity, snapshot, doc_id), locations in groups.items():
        for sources in pairs(locations):
            findings.append(_finding("duplicate_document_id", {"continuity": continuity, "snapshot": snapshot},
                                     [], sources, "Document ID is declared by multiple active candidates", doc_id))
    for (continuity, snapshot, alias), entries in aliases.items():
        for i, (owner, left) in enumerate(entries):
            for other, right in entries[i + 1:]:
                if owner != other and left["path"] != right["path"]:
                    findings.append(_finding("ambiguous_alias", {"continuity": continuity, "snapshot": snapshot},
                                             [], [left, right], "Alias identifies multiple documents", alias))
    for (continuity, snapshot, _), locations in passages.items():
        for sources in pairs(locations):
            findings.append(_finding("repeated_passage", {"continuity": continuity, "snapshot": snapshot},
                                     [], sources, "Substantive passage is repeated", "repeated passage"))

    for path, (record, parsed, text) in active.items():
        meta = parsed.metadata
        scope = {"continuity": meta["continuity"], "snapshot": meta["snapshot"]}
        for target in meta.get("links", []) + ([meta["parent_document_id"]] if "parent_document_id" in meta else []):
            matches = groups.get((scope["continuity"], scope["snapshot"], target), [])
            if not matches:
                findings.append(_finding("broken_reference", scope, [], [_location(path, record["sha256"], 1)],
                                         "Document reference has no active target in scope", target,
                                         basis=_basis({"target": target})))
        for link in record["unresolved_links"]:
            link_loc = _location(path, record["sha256"], link["line"])
            try:
                status = _fact_status(link_loc, parsed, text)
            except ValueError:
                findings.append(_finding("unknown_scope", scope, [], [link_loc],
                                         "Section status cannot be established", "unresolved"))
                continue
            if status in _HISTORICAL:
                continue
            # Explicit section IDs are not GitHub-generated heading slugs.
            if link["reason"] == "missing_anchor" and "#" in link["target"]:
                target_url = urlsplit(link["target"])
                raw, fragment = unquote(target_url.path), unquote(target_url.fragment)
                destination = (raw.lstrip("/") if raw.startswith("/")
                               else str(PurePosixPath(path).parent / raw)) if raw else path
                destination = os.path.normpath(destination)
                target = documents.get(destination)
                if target and target[2] is not None and fragment in _explicit_anchors(target[0], target[2]):
                    continue
            findings.append(_finding("broken_reference", scope, [], [_location(path, record["sha256"], link["line"])],
                                     "Markdown reference cannot be resolved", link["target"],
                                     basis=_basis({"target": link["target"]})))

    owners = defaultdict(list)
    old_owners = defaultdict(list)
    references = defaultdict(list)
    for fact in facts:
        source = fact["source"]
        if not _current(source, documents):
            findings.append(_finding("stale_declaration",
                                     {"continuity": fact["continuity"], "snapshot": fact["snapshot"]},
                                     [fact["fact_key"]], [source],
                                     "Declaration source changed or is unavailable", fact["fact_key"], basis=_basis(fact)))
            continue
        entry = documents[source["path"]]
        parsed = entry[1]
        if (parsed is None or parsed.diagnostics
                or any(parsed.metadata.get(k) != fact[k] for k in ("document_id", "continuity", "snapshot"))):
            raise ValueError("Fact declaration does not match source metadata")
        if any(d.code != "unknown_field" for d in validate_metadata(parsed.metadata)):
            raise ValueError("Fact declaration refers to invalid metadata")
        section_status = _fact_status(source, parsed, entry[2])
        if fact["role"] == "owner":
            group = (fact["continuity"], fact["snapshot"], fact["fact_key"])
            if source["path"] in active and section_status in _ACTIVE:
                owners[group].append(fact)
            elif source["path"] in historical or section_status in _HISTORICAL:
                old_owners[group].append(fact)
        elif source["path"] in active and section_status in _ACTIVE:
            references[(fact["continuity"], fact["snapshot"], fact["fact_key"])].append(fact)

    for (continuity, snapshot, key), claims in references.items():
        if not owners[(continuity, snapshot, key)]:
            for claim in claims:
                findings.append(_finding("broken_reference", {"continuity": continuity, "snapshot": snapshot},
                                         [key], [claim["source"]],
                                         "Fact reference has no active owner in scope", key,
                                         basis=_basis(claim)))

    for (continuity, snapshot, key), claims in owners.items():
        scope = {"continuity": continuity, "snapshot": snapshot}
        for index, left in enumerate(claims):
            for right in claims[index + 1:]:
                sources = [left["source"], right["source"]]
                basis = _basis(left, right)
                if left["source"]["path"] != right["source"]["path"]:
                    findings.append(_finding("competing_owners", scope, [key], sources,
                                             "Multiple active documents claim ownership", key, basis=basis))
                a, b = left.get("value"), right.get("value")
                if a and b and a["domain"] == b["domain"] and a["item"] != b["item"]:
                    findings.append(_finding("inconsistent_values", scope, [key], sources,
                                             "Distinct explicit values in the same comparison domain", key, basis=basis))
        for current in claims:
            for old in old_owners[(continuity, snapshot, key)]:
                a, b = current.get("value"), old.get("value")
                if a and b and a["domain"] == b["domain"] and a["item"] != b["item"]:
                    findings.append(_finding("historical_difference", scope, [key], [current["source"], old["source"]],
                                             "Historical value differs from a current candidate", key,
                                             basis=_basis(current, old)))
    return documents, findings


def _merge(existing, detected):
    merged = {item["id"]: item for item in existing}
    for item in detected:
        merged.setdefault(item["id"], item)
    return sorted(merged.values(), key=lambda item: item["id"])


def scan(root):
    """Scan and persist findings; existing manual and reviewed records are retained."""
    with _workspace(root) as (root_fd, story):
        try:
            facts_bytes = _read_at(story, _FACTS)
        except FileNotFoundError:
            facts_bytes = None
        facts = _declarations(_json(facts_bytes) if facts_bytes is not None else {"schema_version": "1", "facts": []})
        state = _load_findings(story)
        documents, detected = _scan(root, root_fd, facts)
        findings = _merge(state["findings"], detected)
        for item in findings:
            if item["state"] == "reviewed" and any(not _current(s, documents) for s in item["reviewed_sources"]):
                item["decision_history"].append(item["decision_ref"])
                item["state"], item["decision_ref"], item["reviewed_sources"] = "open", None, None
        scan_state = {"facts_sha256": hashlib.sha256(facts_bytes).hexdigest() if facts_bytes is not None else None,
                      "sources": {path: entry[0]["sha256"] for path, entry in sorted(documents.items())}}
        _save(story, _FINDINGS, {"schema_version": "1", "findings": findings, "scan_state": scan_state})
        return {"findings": findings, "stale": [item["id"] for item in findings
                if any(not _current(s, documents) for s in (item["reviewed_sources"] or item["sources"]))]}


def add_manual(root, scope, sources, reason, topic, fact_keys=()):
    """Persist a human-identified possible conflict without selecting a resolution."""
    if set(scope) != {"continuity", "snapshot"} or not all(_id(v) for v in scope.values()):
        raise ValueError("Manual conflicts require an explicit continuity and snapshot")
    if len(sources) != 2 or not reason.strip() or not topic.strip() or not all(_id(k) for k in fact_keys):
        raise ValueError("Invalid manual conflict")
    for source in sources:
        _source(source)
    with _workspace(root) as (root_fd, story):
        state = _load_findings(story)
        documents = _documents(root, root_fd)
        for source in sources:
            if not _current(source, documents):
                raise ValueError("Manual conflict source is stale or unreadable")
            if _scope(documents[source["path"]][1]) != scope:
                raise ValueError("Manual conflict source scope does not match")
        item = _finding("prose_contradiction", scope, fact_keys, sources, reason, topic, "manual")
        state["findings"] = _merge(state["findings"], [item])
        _save(story, _FINDINGS, state)
        return item["id"]


def resolve(root, finding_id, decision_ref, reviewed_sources=None):
    """Record an explicit editorial decision reference; never create a ledger entry."""
    if not _id(decision_ref):
        raise ValueError("A ledger decision ID is required")
    with _workspace(root) as (root_fd, story):
        state = _load_findings(story)
        findings = state["findings"]
        documents = _documents(root, root_fd)
        item = next((f for f in findings if f["id"] == finding_id), None)
        if item is None:
            raise ValueError("Finding not found")
        sources = reviewed_sources if reviewed_sources is not None else item["sources"]
        if (not isinstance(sources, list) or len(sources) != len(item["sources"])
                or sorted(s["path"] for s in sources) != sorted(s["path"] for s in item["sources"])):
            raise ValueError("Reviewed sources must identify the original paths")
        for source in sources:
            _source(source)
        if any(not _current(s, documents) for s in sources):
            raise ValueError("Stale finding requires re-review against current sources")
        if any(_scope(documents[s["path"]][1]) != item["scope"] for s in sources):
            raise ValueError("Reviewed source scope does not match")
        if item["state"] == "reviewed":
            item["decision_history"].append(item["decision_ref"])
        item["state"], item["decision_ref"], item["reviewed_sources"] = "reviewed", decision_ref, sources
        _save(story, _FINDINGS, state)


def review_sheet(root, name):
    """Write a create-only private HTML sheet containing both exact source excerpts."""
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("Sheet name must be a single filename")
    with _workspace(root) as (root_fd, story):
        findings = _load_findings(story)["findings"]
        documents = _documents(root, root_fd)
        rows = []
        for item in findings:
            sides = []
            for source in (item["reviewed_sources"] or item["sources"]):
                current = _current(source, documents)
                text = documents[source["path"]][2] if current else None
                excerpt = "\n".join(text.splitlines()[source["start"] - 1:source["end"]]) if current else "STALE OR UNAVAILABLE"
                label = f'{source["path"]}:{source["start"]}-{source["end"]} SHA-256 {source["sha256"]}'
                sides.append(f"<td><strong>{html.escape(label)}</strong><pre>{html.escape(excerpt)}</pre></td>")
            while len(sides) < 2:
                sides.append("<td>No second source available</td>")
            title = f'{item["kind"]}: {item["topic"]} — {item["reason"]} ({item["state"]})'
            rows.append(f'<section><h2>{html.escape(title)}</h2><p>{html.escape(item["id"])}</p>'
                        f'<table><tr>{"".join(sides)}</tr></table></section>')
        try:
            os.mkdir("reports", 0o700, dir_fd=story)
        except FileExistsError:
            pass
        reports = os.open("reports", _DIR, dir_fd=story)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=reports)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                output.write('<!doctype html><meta charset="utf-8"><title>Private conflict review</title>'
                             '<style>table{width:100%;table-layout:fixed}td{width:50%;vertical-align:top;'
                             'border:1px solid;padding:1em;overflow-wrap:anywhere}pre{white-space:pre-wrap}'
                             '</style><h1>Private conflict review</h1>'
                             '<p>Review candidates only; a clean scan does not establish consistency.</p>'
                             + "".join(rows))
        finally:
            os.close(reports)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan")
    sheet = commands.add_parser("sheet")
    sheet.add_argument("name")
    manual = commands.add_parser("manual")
    manual.add_argument("--continuity", required=True)
    manual.add_argument("--snapshot", required=True)
    manual.add_argument("--source", nargs=4, action="append", metavar=("PATH", "SHA256", "START", "END"), required=True)
    manual.add_argument("--reason", required=True)
    manual.add_argument("--topic", required=True)
    manual.add_argument("--fact-key", action="append", default=[])
    decision = commands.add_parser("resolve")
    decision.add_argument("finding_id")
    decision.add_argument("--decision-ref", required=True)
    decision.add_argument("--source", nargs=4, action="append", metavar=("PATH", "SHA256", "START", "END"))
    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            result = scan(args.root)
            print(json.dumps({"findings": len(result["findings"]), "stale": len(result["stale"]),
                              "open": sum(f["state"] == "open" for f in result["findings"])}))
        elif args.command == "sheet":
            review_sheet(args.root, args.name)
            print("Private review sheet created.")
        elif args.command == "manual":
            sources = [_location(path, digest, int(start), int(end)) for path, digest, start, end in args.source]
            add_manual(args.root, {"continuity": args.continuity, "snapshot": args.snapshot},
                       sources, args.reason, args.topic, args.fact_key)
            print("Manual finding recorded.")
        else:
            sources = ([_location(path, digest, int(start), int(end)) for path, digest, start, end in args.source]
                       if args.source else None)
            resolve(args.root, args.finding_id, args.decision_ref, sources)
            print("Editorial decision reference recorded.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Conflict review failed: {type(exc).__name__}. Check private inputs and permissions.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
