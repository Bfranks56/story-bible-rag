"""Resolve author-approved source-map grants into exact, review-gated evidence."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import os

from src import bible_conflicts as conflicts
from src.bible_format import read_metadata, validate_metadata
from src.ledger import approves, read_ledger, resolves, validate_grant
from src.sections import parse_sections
from src.sources import discover


@dataclass(frozen=True)
class Grant:
    fact_key: str
    owner_id: str
    path: str
    sha256: str
    start: int
    end: int
    status: str
    decision_ref: str
    aliases: tuple[str, ...] | None = None

    def as_dict(self):
        result = {key: getattr(self, key) for key in (
            "fact_key", "owner_id", "path", "sha256", "start", "end", "status", "decision_ref")}
        if self.aliases is not None:
            result["aliases"] = list(self.aliases)
        return result


@dataclass(frozen=True)
class SourceMap:
    schema_version: str
    continuity: str
    snapshot: str
    grants: tuple[Grant, ...]


@dataclass(frozen=True)
class Ownership:
    fact_key: str
    owner_id: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    citation_id: str
    continuity: str
    snapshot: str
    path: str
    sha256: str
    start: int
    end: int
    headings: tuple[str, ...]
    body: str
    fact_keys: tuple[str, ...]
    owner_ids: tuple[str, ...]
    ownership: tuple[Ownership, ...]


@dataclass(frozen=True)
class Canon:
    continuity: str
    snapshot: str
    evidence: tuple[Evidence, ...]
    exclusions: dict[str, int]


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _read_optional(directory, name):
    try:
        return conflicts._read_at(directory, name)
    except FileNotFoundError:
        return None


def _map(data):
    source_map = conflicts._json(data)
    conflicts._object(source_map, ("schema_version", "continuity", "snapshot", "grants"))
    if (source_map["schema_version"] != "1"
            or not all(conflicts._id(source_map[k]) for k in ("continuity", "snapshot"))
            or not isinstance(source_map["grants"], list)):
        raise ValueError("Invalid source map")
    grants = []
    for grant in source_map["grants"]:
        validate_grant(grant, reference=True)
        values = dict(grant)
        if "aliases" in values:
            values["aliases"] = tuple(values["aliases"])
        grants.append(Grant(**values))
    return SourceMap(source_map["schema_version"], source_map["continuity"],
                     source_map["snapshot"], tuple(grants))


def _overlap(grant, source):
    return (grant["path"] == source["path"] and grant["start"] <= source["end"]
            and source["start"] <= grant["end"])


def _contains(source, grant):
    return (grant["path"] == source["path"] and grant["sha256"] == source["sha256"]
            and source["start"] <= grant["start"] <= grant["end"] <= source["end"])


def _withheld(grant, findings, decisions, continuity, snapshot, documents):
    for finding in findings:
        scope = finding["scope"]
        if finding["kind"] == "historical_difference":
            continue
        sources = finding["sources"]
        def conflicts_with_scope(source):
            entry = documents.get(source["path"])
            actual = conflicts._scope(entry[1]) if entry else {}
            return any(actual[k] != value for k, value in scope.items() if k in actual)

        same_path_stale = any(
            source["path"] == grant["path"]
            and (not conflicts._current(source, documents) or conflicts_with_scope(source))
            for source in sources
        )
        if (any(scope.get(k, v) != v for k, v in (("continuity", continuity), ("snapshot", snapshot)))
                and not same_path_stale):
            continue
        stale = any(not conflicts._current(s, documents) for s in sources)
        affected = (grant["fact_key"] in finding["fact_keys"]
                    or any(_overlap(grant, s) for s in sources)
                    or (finding["kind"] == "unknown_scope"
                        and any(grant["path"] == s["path"] for s in sources))
                    or same_path_stale
                    or (stale and any(grant["path"] == s["path"] for s in sources)))
        if not affected:
            continue
        reviewed = finding["reviewed_sources"]
        history_valid = all(
            (decision := decisions.get(ref)) is not None
            and decision["kind"] == "resolve_finding"
            and decision["finding_id"] == finding["id"]
            and ((decision["continuity"], decision["snapshot"]) == (continuity, snapshot)
                 or all(decision[k] == value for k, value in scope.items()))
            for ref in finding["decision_history"]
        )
        def source_in_scope(source, expected):
            parsed = documents[source["path"]][1]
            explicit = conflicts._scope(parsed)
            return all(explicit.get(k, v) == v for k, v in expected.items())

        target_scope = {"continuity": continuity, "snapshot": snapshot}
        if (finding["state"] != "reviewed" or not resolves(decisions, finding, continuity, snapshot)
                or not history_valid
                or any(not conflicts._current(s, documents) for s in reviewed)
                or (finding["kind"] == "unknown_scope" and len(scope) < 2 and stale
                    and (any(target_scope[k] != value for k, value in scope.items())
                         or any(conflicts._scope(documents[s["path"]][1]) != target_scope for s in reviewed)))
                or any(not (source_in_scope(s, scope) or source_in_scope(s, target_scope)) for s in reviewed)
                or not any(_contains(s, grant) and source_in_scope(s, target_scope) for s in reviewed)):
            return True
    return False


def resolve(root):
    """Return eligible evidence, or raise on an invalid or stale snapshot.

    The private ledger is an author-controlled trust boundary. A citation ID
    identifies a range; it does not establish that its prose supports a claim.
    """
    discovery = discover(root)
    root_fd = os.open(root, conflicts._DIR)
    story = None
    try:
        story = os.open(".story", conflicts._DIR, dir_fd=root_fd)
        source_map = _map(conflicts._read_at(story, "source-map.json"))
        continuity, snapshot = source_map.continuity, source_map.snapshot
        grants = tuple(grant.as_dict() for grant in source_map.grants)
        counts = Counter(discovery.exclusions)
        if not grants:
            counts["unmapped"] = len(discovery.paths)
            return Canon(continuity, snapshot, (), dict(sorted(counts.items())))

        decisions = read_ledger(conflicts._read_at(story, "ledger.json"))
        findings_data = conflicts._json(conflicts._read_at(story, "conflicts.json"))
        findings = conflicts._validate_findings(findings_data)
        facts_bytes = _read_optional(story, "facts.json")
        facts = conflicts._declarations(
            conflicts._json(facts_bytes) if facts_bytes is not None else {"schema_version": "1", "facts": []})
        documents = conflicts._documents(root, root_fd)
        state = findings_data["scan_state"]
        if (state is None or state["facts_sha256"] != (_digest(facts_bytes) if facts_bytes is not None else None)
                or state["sources"] != {p: d[0]["sha256"] for p, d in documents.items()}):
            raise ValueError("Conflict scan is missing or stale")
        if not set(discovery.paths) <= documents.keys():
            raise ValueError("Conflict scan does not cover discovered sources")
        _, detected = conflicts._scan(root, root_fd, facts, documents=documents,
                                      eligible_paths=set(discovery.paths))
        findings = conflicts._merge(findings, detected)

        owners = {}
        candidates = set(discovery.paths)
        mapped = set()
        resolved = []
        for grant in grants:
            path = grant["path"]
            mapped.add(path)
            if path not in candidates:
                raise ValueError("Mapped source is not discoverable")
            data = conflicts._read_source(root_fd, path)
            if _digest(data) != grant["sha256"] or documents[path][0]["sha256"] != grant["sha256"]:
                raise ValueError("Mapped source changed")
            document = parse_sections(path, data)
            if any(d.code != "missing_front_matter" for d in document.diagnostics):
                raise ValueError("Malformed source metadata")
            sections = [s for s in document.sections
                        if s.start_line <= grant["start"] <= grant["end"] <= s.end_line]
            if len(sections) != 1:
                raise ValueError("Grant range must lie within one section")
            meta = document.metadata
            errors = [d for d in validate_metadata(meta) if d.code not in {"missing_field", "unknown_field"}]
            if errors or any(d.startswith("contradictory_") for d in documents[path][0]["diagnostics"]):
                raise ValueError("Invalid or contradictory source metadata")
            for key, value in (("continuity", continuity), ("snapshot", snapshot),
                               ("document_id", grant["owner_id"])):
                if key in meta and meta[key] != value:
                    raise ValueError("Grant contradicts source scope or owner")
            parsed = read_metadata(data.decode("utf-8-sig"))
            if "section_statuses" in meta and "status" not in meta:
                raise ValueError("Section status requires document status")
            if "status" in meta:
                status = conflicts._fact_status(grant, parsed, data.decode("utf-8-sig"))
                if status != grant["status"]:
                    raise ValueError("Grant contradicts source status")
            if not approves(decisions, grant, continuity, snapshot):
                raise ValueError("Grant lacks a matching author decision")
            if grant["status"] in {"DRAFT", "OPEN", "ELEVATED", "LOCKED"}:
                previous = owners.setdefault(grant["fact_key"], grant["owner_id"])
                if previous != grant["owner_id"]:
                    raise ValueError("Multiple active owners for fact")
            resolved.append((grant, sections[0], data))

        counts["unmapped"] = len(candidates - mapped)
        evidence = {}
        for grant, section, data in resolved:
            if grant["status"] != "LOCKED":
                counts["non_locked"] += 1
                continue
            if _withheld(grant, findings, decisions, continuity, snapshot, documents):
                counts["disputed"] += 1
                continue
            identity = [continuity, snapshot, grant["path"], grant["sha256"], grant["start"], grant["end"]]
            citation_id = _digest(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode())
            entry = evidence.setdefault(citation_id, [grant, section, data, set(), set(), set()])
            entry[3].add(grant["fact_key"])
            entry[4].add(grant["owner_id"])
            entry[5].add((grant["fact_key"], grant["owner_id"], tuple(grant.get("aliases", []))))
        result = []
        for citation_id, (grant, section, data, keys, owner_ids, ownership) in sorted(evidence.items()):
            lines = data.decode("utf-8").splitlines(keepends=True)
            result.append(Evidence(citation_id, continuity, snapshot, grant["path"], grant["sha256"],
                                   grant["start"], grant["end"], section.headings,
                                   "".join(lines[grant["start"] - 1:grant["end"]]),
                                   tuple(sorted(keys)), tuple(sorted(owner_ids)),
                                   tuple(Ownership(*item) for item in sorted(ownership))))
        return Canon(continuity, snapshot, tuple(result), dict(sorted(counts.items())))
    finally:
        if story is not None:
            os.close(story)
        os.close(root_fd)
