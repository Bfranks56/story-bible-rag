"""Read and validate the shared story-bible metadata contract."""

from dataclasses import dataclass
import re
from typing import Any

import yaml


STATUSES = frozenset({"DRAFT", "OPEN", "ELEVATED", "LOCKED", "SUPERSEDED", "REJECTED"})
KINDS = frozenset({
    "character", "world", "institution", "technology", "mobile_suit",
    "relationship", "dynamic", "concept", "story", "arc", "supplement",
})
REQUIRED_FIELDS = (
    "schema_version", "document_id", "title", "kind", "continuity",
    "snapshot", "version", "status",
)
_OPTIONAL_FIELDS = {"links", "aliases", "parent_document_id", "section_statuses"}
_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")


@dataclass(frozen=True)
class Diagnostic:
    code: str
    location: str
    remedy: str


@dataclass(frozen=True)
class MetadataRead:
    metadata: dict[str, Any]
    body: str
    diagnostics: tuple[Diagnostic, ...]
    original_text: str = ""


class _StrictLoader(yaml.SafeLoader):
    def construct_object(self, node, deep=False):
        try:
            return super().construct_object(node, deep=deep)
        except yaml.YAMLError:
            raise
        except Exception as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a YAML node",
                node.start_mark,
                f"{type(exc).__name__}: {exc}",
                node.start_mark,
            ) from exc

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(None, None, "expected a mapping", node.start_mark)
        mapping = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise yaml.constructor.ConstructorError(None, None, "merge keys are not permitted", key_node.start_mark)
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise yaml.constructor.ConstructorError(None, None, "mapping keys must be strings", key_node.start_mark)
            if key in mapping:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key: {key}", key_node.start_mark)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _safe_exception_location(exc: BaseException) -> str:
    """Return a diagnostic location without allowing recovery itself to fail."""
    try:
        mark = getattr(exc, "problem_mark", None)
        if mark is None:
            mark = getattr(exc, "context_mark", None)
        if mark is not None:
            line = getattr(mark, "line", None)
            if isinstance(line, int) and line >= 0:
                return f"line {line + 2}"
    except Exception:
        pass
    return "front matter"


def read_metadata(text: str) -> MetadataRead:
    """Read front matter without guessing missing values or discarding unknown fields.

    The input is decoded UTF-8 text. The body is retained verbatim.
    """
    lines = text.splitlines(keepends=True)
    opening = lines[0].rstrip("\r\n") if lines else ""
    if not lines or opening != "---":
        return MetadataRead({}, text, (
            Diagnostic("missing_front_matter", "line 1", "Add YAML front matter before the Markdown body."),
        ), text)
    end = next((i for i in range(1, len(lines))
                 if lines[i].rstrip("\r\n") == "---"), None)
    if end is None:
        return MetadataRead({}, text, (
            Diagnostic("unterminated_front_matter", "line 1", "Close front matter with a --- line."),
        ), text)
    source = "".join(lines[1:end])
    body = "".join(lines[end + 1:])
    try:
        for event in yaml.parse(source, Loader=_StrictLoader):
            if isinstance(event, yaml.AliasEvent):
                return MetadataRead({}, text, (
                    Diagnostic("yaml_alias", f"line {event.start_mark.line + 2}",
                               "Replace YAML aliases with explicit values."),
                ), text)
        metadata = yaml.load(source, Loader=_StrictLoader)
    except yaml.YAMLError as exc:
        location = _safe_exception_location(exc)
        problem = getattr(exc, "problem", "") or ""
        code = "duplicate_key" if problem.startswith("duplicate key:") else "invalid_yaml"
        return MetadataRead({}, text, (
            Diagnostic(code, location, "Correct the YAML and use unique string keys without merge keys."),
        ), text)
    except Exception as exc:
        return MetadataRead({}, text, (
            Diagnostic(
                "invalid_yaml",
                _safe_exception_location(exc),
                "Preserve this input for review and correct the YAML constructor error.",
            ),
        ), text)
    if not isinstance(metadata, dict):
        return MetadataRead({}, text, (
            Diagnostic("front_matter_not_mapping", "front matter", "Use a YAML mapping for front matter."),
        ), text)
    return MetadataRead(metadata, body, (), text)


def validate_metadata(metadata: dict[str, Any]) -> tuple[Diagnostic, ...]:
    """Validate metadata independently of headings and cross-document resolution."""
    diagnostics = []

    def add(code, location, remedy):
        diagnostics.append(Diagnostic(code, location, remedy))

    def valid_string(value):
        return isinstance(value, str) and bool(value.strip()) and value == value.strip()

    def valid_id(value):
        return isinstance(value, str) and _ID.fullmatch(value) is not None

    for field in REQUIRED_FIELDS:
        if field not in metadata or metadata[field] is None or metadata[field] == "":
            add("missing_field", field, f"Resolve and declare {field}; do not guess.")
        elif not valid_string(metadata[field]):
            add("invalid_field", field, "Declare a nonempty, unpadded YAML string.")

    for field in sorted(metadata.keys() - set(REQUIRED_FIELDS) - _OPTIONAL_FIELDS):
        add("unknown_field", str(field), "Preserve this legacy field and review how it maps to the contract.")

    if "schema_version" in metadata and valid_string(metadata["schema_version"]) and metadata["schema_version"] != "1":
        add("invalid_schema_version", "schema_version", 'Use the supported format schema version "1".')
    for field in ("document_id", "continuity", "snapshot"):
        if field in metadata and valid_string(metadata[field]) and not valid_id(metadata[field]):
            add("invalid_id", field, "Use a stable lowercase ID containing letters, digits, '.', '_' or '-'.")
    if "kind" in metadata and valid_string(metadata["kind"]) and metadata["kind"] not in KINDS:
        add("invalid_kind", "kind", "Declare one of the documented kinds.")
    if "status" in metadata and valid_string(metadata["status"]) and metadata["status"] not in STATUSES:
        add("invalid_status", "status", "Declare one of the documented uppercase statuses.")

    parent = metadata.get("parent_document_id")
    if "parent_document_id" in metadata and not valid_id(parent):
        add("invalid_id", "parent_document_id", "Declare the stable document ID of the parent.")
    if metadata.get("kind") == "supplement" and "parent_document_id" not in metadata:
        add("missing_field", "parent_document_id", "Resolve and declare the supplement's parent document ID.")
    if metadata.get("kind") != "supplement" and "parent_document_id" in metadata:
        add("invalid_parent", "parent_document_id", "Use a parent only for a supplement.")
    if valid_id(parent) and parent == metadata.get("document_id"):
        add("invalid_parent", "parent_document_id", "A supplement cannot be its own parent.")

    links = metadata.get("links")
    if "links" in metadata:
        if not isinstance(links, list):
            add("invalid_links", "links", "Use a list of target document IDs.")
        else:
            seen = set()
            for index, value in enumerate(links):
                location = f"links[{index}]"
                if not valid_id(value):
                    add("invalid_id", location, "Use a target document ID.")
                elif value in seen:
                    add("duplicate_id", location, "List each target document ID once.")
                else:
                    seen.add(value)

    aliases = metadata.get("aliases")
    if "aliases" in metadata:
        if not isinstance(aliases, list):
            add("invalid_aliases", "aliases", "Use a list of mappings with id and name.")
        else:
            seen = set()
            for index, alias in enumerate(aliases):
                location = f"aliases[{index}]"
                if not isinstance(alias, dict) or set(alias) != {"id", "name"}:
                    add("invalid_alias", location, "Declare exactly id and name for each alias.")
                    continue
                if not valid_id(alias["id"]):
                    add("invalid_id", f"{location}.id", "Use a stable alias ID.")
                elif alias["id"] in seen:
                    add("duplicate_id", f"{location}.id", "Use each alias ID once.")
                else:
                    seen.add(alias["id"])
                if not valid_string(alias["name"]):
                    add("invalid_alias", f"{location}.name", "Declare a nonempty, unpadded alias name.")

    sections = metadata.get("section_statuses")
    if "section_statuses" in metadata:
        if not isinstance(sections, dict):
            add("invalid_section_statuses", "section_statuses", "Map stable section IDs to statuses.")
        else:
            for section, status in sections.items():
                if not valid_id(section):
                    add("invalid_id", f"section_statuses.{section}", "Use a stable section ID.")
                if not isinstance(status, str) or status not in STATUSES:
                    add("invalid_status", f"section_statuses.{section}", "Declare one of the documented uppercase statuses.")
    return tuple(diagnostics)


def validate_supplement_parent(
    supplement: dict[str, Any], parent: dict[str, Any] | None,
) -> tuple[Diagnostic, ...]:
    """Compare a supplement with an explicitly supplied parent; do not discover files.

    Both supplied metadata mappings must pass validate_metadata apart from
    unknown legacy fields. Invalid input raises ValueError rather than appearing
    aligned. None or a different document ID means the parent is unknown.
    """
    if supplement.get("kind") != "supplement":
        raise ValueError("Expected supplement metadata.")
    for label, metadata in (("supplement", supplement), ("parent", parent)):
        if metadata is not None:
            errors = [d for d in validate_metadata(metadata) if d.code != "unknown_field"]
            if errors:
                raise ValueError(f"Invalid {label} metadata: {errors[0].code} at {errors[0].location}.")

    if parent is None or parent["document_id"] != supplement["parent_document_id"]:
        return (Diagnostic(
            "unknown_parent", "parent_document_id",
            "Resolve the supplement's parent document ID for review.",
        ),)

    findings = []
    for field in ("snapshot", "continuity"):
        if supplement[field] != parent[field]:
            findings.append(Diagnostic(
                f"{field}_mismatch", field,
                f"Resolve the supplement and parent {field} difference.",
            ))
    return tuple(findings)
