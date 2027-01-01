# Story-bible Markdown format

This contract describes a reviewable format, not a grant of canon approval. Files
are UTF-8 Markdown with a YAML mapping as front matter, delimited by `---` lines
at the very beginning. Use explicit string values (quote values such as `"1"`
and `"2.0"` that YAML could otherwise interpret as numbers). YAML mapping keys
must be strings and unique at every level. YAML aliases and merge keys are not
permitted. Do not copy unresolved values from filenames or invent them; leave
them missing or null for editorial review.

## Metadata

All eight fields are required nonempty, unpadded strings:

| Field | Meaning |
| --- | --- |
| `schema_version` | Format schema version; the supported value is `"1"`. |
| `document_id` | Stable ID of this document, unchanged when its title or file path changes. |
| `title` | Human-readable document title. |
| `kind` | One of `character`, `world`, `institution`, `technology`, `mobile_suit`, `relationship`, `dynamic`, `concept`, `story`, `arc`, `supplement`. |
| `continuity` | Stable ID of the continuity to which the document belongs. |
| `snapshot` | Stable ID of the shared canon release, not this document's edit version. |
| `version` | This document's edit version, independent of the schema and shared snapshot. |
| `status` | Document status, one of the values below. |

IDs are lowercase ASCII letters and digits, with optional single `.`, `_` or
`-` separators between runs of letters or digits. IDs must remain stable when
names or paths change; assign them deliberately rather than deriving them on
read. Resolution and uniqueness across documents are later review tasks.

Optional metadata:

- `links`: a list of explicit target document IDs. Use those IDs even when a
  Markdown link also supplies a path or heading; a title or filename is not an ID.
- `aliases`: a list of mappings with exactly `id` (a stable alias ID) and `name`
  (the displayed alias). An alias points to the containing document; its name
  may change without changing its ID.
- `parent_document_id`: required for `supplement` and forbidden for other kinds;
  identifies its parent by document ID, never by title or path.
- `section_statuses`: a mapping from stable section IDs to explicit statuses.

Unknown legacy fields are retained and reported for review; they are not
automatically mapped to authoritative fields. Declarations belong in front
matter only, not duplicated in the body. `version` and `snapshot` are distinct
even when their values happen to look alike.

## Status and approval

`DRAFT` is work in progress, `OPEN` is unresolved, `ELEVATED` is a review
candidate, `LOCKED` is a lock declaration, and `SUPERSEDED` and `REJECTED` are
historical. A declaration alone does not establish approval: only approved
`LOCKED` material may participate in canon answers. A filename never establishes
status.

Give each H2 a stable explicit ID using `## Heading {#section-id}`. Declare a
section with a different status in `section_statuses` using that ID. A differing
section is excluded from blanket document approval; its own status is not itself
an approval. If a section mixes statuses, do not approve it wholesale: review a
specific range or split it into separately identified sections. Absence of a
section override means only that the document declaration applies; it does not
prove approval. Resolve missing status and governance decisions through review.

## Body structure

Use exactly one H1, matching `title`. Use the following H2 sections in order
for the declared kind, followed by `Revision notes` in every kind. H3 and lower
headings carry details within their parent section. Keep unusual legacy material
for review rather than deleting it or inventing content to fill a section.

| Kind | Ordered H2 sections before `Revision notes` |
| --- | --- |
| `character` | Identity; Motivation; Voice; Behavior; Arc; Knowledge limits |
| `world`, `institution` | Governance; Rules; Constraints; Exceptions |
| `technology`, `mobile_suit` | Design; Capabilities; Limitations; Dependencies |
| `relationship`, `dynamic` | Participants; Changes over time; Disclosure history |
| `concept` | Definition; Scope; Boundaries; Linked examples |
| `story`, `arc` | Ordered events; Participants; Consequences; Unresolved beats |
| `supplement` | Scope; Referenced sections |

Revision notes describe edits and may reference older versions; they do not
override current front-matter declarations. The metadata validator checks
declarations only, not Markdown section structure, ID existence across files,
or approval.

## Copying a template

Copy the appropriate file from [bible-templates](bible-templates/). Replace
every angle-bracket placeholder with a deliberately assigned value, using the
same title in front matter and the H1. Select the declared kind explicitly;
the filename or folder does not determine it. New documents start as `DRAFT`.
Neither a template nor a status declaration confers approval. Do not copy
`LOCKED` or an approval claim into new work.

The H2 headings in each template, including revision notes, are required as
listed above; their contents may remain unresolved. Do not manufacture lore to
fill them. Optional details belong under these sections as H3 or lower headings,
and optional metadata is described above. Preserve unusual legacy sections
under an appropriate H2 or as additional clearly identified H2 sections for
review; do not discard them merely to fit a template.

For a fact owned by another document in the same continuity and snapshot, link
to that owner by stable document ID in `links` and, where useful, to its
specific section. Do not repeat the authoritative fact; use the local section
for this document's distinct perspective or consequences. If ownership is
unclear, leave it unresolved for review rather than choosing an owner by path,
title, or recency.

| Declared kind | Template |
| --- | --- |
| `character` | [Character](bible-templates/character.md) |
| `world`, `institution` | [World or institution](bible-templates/world-institution.md) |
| `technology`, `mobile_suit` | [Technology or mobile suit](bible-templates/technology-mobile-suit.md) |
| `relationship`, `dynamic` | [Relationship or dynamic](bible-templates/relationship-dynamic.md) |
| `concept` | [Concept](bible-templates/concept.md) |
| `story`, `arc` | [Story or arc](bible-templates/story-arc.md) |
| `supplement` | [Supplement](bible-templates/supplement.md) |

For a paired template, change the default `kind` to the applicable listed value
when necessary. P1A.1 classifies inventory paths, not document kinds: its
active candidates must be reviewed for their actual type; a supplement
classification suggests the supplement template but still requires review.
Historical copies, drafts, exercises, scripts and unclassified items also
require review rather than automatic conversion. For any legacy kind not in
the table, retain its material and flag the kind for review; do not infer a kind
from its folder or silently remap it.

For a supplement, resolve `parent_document_id` to an existing parent in the
same continuity and shared `snapshot`. Record the referenced section IDs under
Referenced sections. An unknown parent, different snapshot or different
continuity is a review finding; resolve it before treating the supplement as
aligned. `src.bible_format.validate_supplement_parent(supplement, parent)`
compares already-read metadata and returns these findings; pass `None` when the
parent is unknown. Both supplied mappings must pass `validate_metadata` except
for unknown legacy fields, or this check raises `ValueError`. It neither finds
documents nor grants approval; a clean `validate_metadata` result alone does not
establish alignment.

## Synthetic example

```markdown
---
schema_version: "1"
document_id: character.aster
title: Aster
kind: character
continuity: example.main
snapshot: release.2026
version: "2.0"
status: DRAFT
links:
  - world.garden
aliases:
  - id: alias.stargazer
    name: Stargazer
section_statuses:
  knowledge-limits: OPEN
---
# Aster

## Identity {#identity}

A synthetic example.

## Motivation {#motivation}
## Voice {#voice}
## Behavior {#behavior}
## Arc {#arc}
## Knowledge limits {#knowledge-limits}
## Revision notes {#revision-notes}
```
