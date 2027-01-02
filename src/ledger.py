"""Validate the author-controlled local decision ledger; never create decisions."""

from datetime import datetime
import re

from src import bible_conflicts as conflicts
from src.bible_format import STATUSES


def validate_grant(grant, *, reference):
    fields = ("fact_key", "owner_id", "path", "sha256", "start", "end", "status")
    conflicts._object(grant, fields + (("decision_ref",) if reference else ()), ("aliases",))
    for field in ("fact_key", "owner_id"):
        if not conflicts._id(grant[field]):
            raise ValueError("Invalid grant identifier")
    if reference and not conflicts._id(grant["decision_ref"]):
        raise ValueError("Invalid decision reference")
    conflicts._source({key: grant[key] for key in ("path", "sha256", "start", "end")})
    if not isinstance(grant["status"], str) or grant["status"] not in STATUSES:
        raise ValueError("Invalid grant status")
    if "aliases" in grant:
        aliases = grant["aliases"]
        if (not isinstance(aliases, list)
                or not all(isinstance(a, str) and a and a == a.strip() for a in aliases)
                or len(set(aliases)) != len(aliases)):
            raise ValueError("Invalid approved aliases")


def read_ledger(data):
    """Return unique, structurally valid decisions indexed by ID."""
    ledger = conflicts._json(data)
    conflicts._object(ledger, ("schema_version", "decisions"))
    if ledger["schema_version"] != "1" or not isinstance(ledger["decisions"], list):
        raise ValueError("Invalid ledger schema")
    decisions = {}
    for item in ledger["decisions"]:
        common = ("id", "continuity", "snapshot", "actor", "timestamp", "reason", "kind")
        if not isinstance(item, dict):
            raise ValueError("Invalid decision")
        kind = item.get("kind")
        if kind == "approve_grant":
            conflicts._object(item, common + ("grant",))
            validate_grant(item["grant"], reference=False)
        elif kind == "resolve_finding":
            conflicts._object(item, common + ("finding_id", "reviewed_sources"))
            if not isinstance(item["finding_id"], str) or not conflicts._SHA.fullmatch(item["finding_id"]):
                raise ValueError("Invalid finding reference")
            sources = item["reviewed_sources"]
            if not isinstance(sources, list) or not 1 <= len(sources) <= 2:
                raise ValueError("Invalid reviewed sources")
            for source in sources:
                conflicts._source(source)
        else:
            raise ValueError("Invalid decision kind")
        if not all(conflicts._id(item[k]) for k in ("id", "continuity", "snapshot")):
            raise ValueError("Invalid decision identifier")
        if item["id"] in decisions or item["actor"] != "author":
            raise ValueError("Duplicate decision or invalid actor")
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise ValueError("Decision requires a reason")
        timestamp = item["timestamp"]
        if not isinstance(timestamp, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", timestamp
        ):
            raise ValueError("Decision timestamp must be ISO 8601 UTC")
        try:
            datetime.fromisoformat(timestamp[:-1] + "+00:00")
        except ValueError as exc:
            raise ValueError("Invalid decision timestamp") from exc
        decisions[item["id"]] = item
    return decisions


def approves(decisions, grant, continuity, snapshot):
    decision = decisions.get(grant["decision_ref"])
    return bool(decision and decision["kind"] == "approve_grant"
                and decision["continuity"] == continuity and decision["snapshot"] == snapshot
                and decision["grant"] == {k: v for k, v in grant.items() if k != "decision_ref"})


def resolves(decisions, finding, continuity, snapshot):
    decision = decisions.get(finding["decision_ref"])
    return bool(decision and decision["kind"] == "resolve_finding"
                and decision["continuity"] == continuity and decision["snapshot"] == snapshot
                and decision["finding_id"] == finding["id"]
                and decision["reviewed_sources"] == finding["reviewed_sources"])
