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

## Private conflict review

P1A.4 annotates facts incrementally in `<root>/.story/facts.json`; it does not
add fields to Markdown metadata or make an authority grant. Assign the stable
fact key, scope, document ID, role and original-byte SHA-256 deliberately.
`source` uses a root-relative path and 1-based inclusive lines within the
Markdown body, without crossing an H1 or H2 heading. Explicit section status
overrides apply to the range. An `owner`
claims ownership; a `reference` points to an existing owner and has no value.
Omit `value` when unknown. To compare values, a reviewer must choose a common
`domain` and stable discrete `item` IDs; distinct items in the same domain are
potentially inconsistent, not an automated judgment about prose. Different
domains or ordinary wording are not compared. No key or value is extracted
from prose, and complete annotation is not required.

```json
{
  "schema_version": "1",
  "facts": [{
    "fact_key": "pilot.ves.signal",
    "document_id": "pilot.ves",
    "continuity": "example.main",
    "snapshot": "release.1",
    "source": {"path": "characters/ves.md", "sha256": "<64 lowercase hex characters>", "start": 12, "end": 12},
    "role": "owner",
    "value": {"domain": "signal.pattern", "item": "two-short"}
  }]
}
```

Replace the digest placeholder with the actual SHA-256. A malformed sidecar or
findings file is an error, never an empty result. Scanning writes
`.story/conflicts.json` privately and prints counts only:

```sh
uv run --locked python -m src.bible_conflicts --root PATH scan
uv run --locked python -m src.bible_conflicts --root PATH sheet review.html
```

For the same all-candidates scope used by strict validation, run
`uv run --locked python -m src.bible_conflicts --root PATH scan --all-candidates`.
The default scan retains its legacy path classifications. Findings from either
scan can be reviewed and resolved through the same private workflow.

The create-only HTML sheet lives under `.story/reports/`, displays exact
digest-bound excerpts side by side and must stay private. A missing target or
unknown scope has only one available source; it is not silently assigned a
second digest. `historical_difference` is separate from current conflicts.
Missing or invalid metadata is `unknown_scope`, not a current conflict.
Matching passages and values are review leads only; a clean scan cannot prove
narrative consistency.

To record a paraphrased contradiction, provide two current source locations
and optionally repeat `--fact-key KEY`; no fact key is required:

```sh
uv run --locked python -m src.bible_conflicts --root PATH manual \
  --continuity example.main --snapshot release.1 --topic signal \
  --reason "Possible contradiction" \
  --source characters/one.md SHA256 START END \
  --source characters/two.md SHA256 START END
```

Use the finding ID from the private findings file to record an explicit
editorial decision already entered in the Canon Audit Ledger:

```sh
uv run --locked python -m src.bible_conflicts --root PATH resolve FINDING_ID --decision-ref decision.example
```

The conflict-review command records an editorial attestation; P1.3 independently
verifies it against the author-controlled ledger below. If source bytes change, scanning
reopens the finding and retains the prior decision reference. Re-review the
current sources and pass one `--source PATH SHA256 START END` for each original
path to `resolve`; the original locations remain in the record. A stale
declaration also remains visible until reviewed. Finding IDs are stable for
unchanged kind, scope, keys, source ranges/digests, reason, topic and relevant
declaration basis; rescans retain
both manual and automatic findings rather than interpreting disappearance as
resolution.
Older topic-independent IDs remain valid and their records and decisions are
preserved. A rescan or manual re-entry creates topic-specific findings for
review without transferring an earlier decision; both records may be visible.
Explicit fact references lacking an active
owner in the same continuity and snapshot are review findings; historical or
out-of-scope owners do not satisfy them.

**P1.3 exclusion contract:** validate the entire findings schema, decision
references against the actual ledger, current source digests and reviewed
ranges before using a review record. Missing, invalid, stale or unverifiable
records fail safely, not as a clean scan. For each unresolved current finding,
withhold grants for its fact keys and for overlapping source ranges, including
findings without keys; unknown scope requires conservative handling of affected
paths. A changed or unavailable source must not release its old disputed range.
Historical differences are informational, not current disputes. An explicitly
reviewed, verified decision can release only its reviewed scope. This contract
is enforced by `src.canon.resolve`; legacy retrieval is not approved evidence.

The findings file's `scan_state` is null until a scan, then records the
SHA-256 of the sidecar bytes (null if absent) and the relative paths and
SHA-256 digests of all scanned Markdown. P1.3 must check this inventory and
sidecar against a fresh safe discovery, not just validate individual findings;
an added, removed or changed source or changed sidecar requires a new scan
before the review state can be trusted. At evidence resolution, automatic
detections are recomputed read-only for P1.1-discovered eligible sources and
compared with persisted findings; missing detections are treated as open.
Excluded archives and other ineligible paths are not promoted to current
owners. Existing findings, including manual findings and reviewed decisions,
are retained. The separate `--all-candidates` scan remains available for
strict validation. Annotation remains optional.

An unresolved finding remains applicable to a changed source path even if
its continuity or snapshot is edited. To review a legitimate scope move,
explicitly supply the current `--source` ranges for all original paths to
`resolve`, and record a matching `resolve_finding` ledger decision scoped to
the target continuity and snapshot. A separate exact grant approval is still
required. Other reviewed paths may remain in the original scope; all must have
current digests and explicit scopes. An `unknown_scope` finding with incomplete
scope can be re-reviewed after metadata establishes a complete target scope:
provide current ranges explicitly, preserve known scope fields, and use a
target-scoped ledger decision. Changed sources whose scope remains unknown
cannot be released by re-review.

## Source ownership and the decision ledger

The private `.story/source-map.json` has `schema_version: "1"`, `continuity`,
`snapshot`, and `grants`. Each grant has `fact_key`, `owner_id`, a relative
`path`, original-byte `sha256`, 1-based inclusive `start` and `end`, `status`,
and `decision_ref`. An optional `aliases` list contains approved strings.
All ranges must fit inside one parsed section in a discovered source. Only
`LOCKED` grants may yield evidence; the other recognized statuses remain
ineligible. A map with no grants yields no evidence.
Section status overrides must target unique, explicitly identified H2 headings;
an H1 starts a new section scope. Overrides cannot revive a `SUPERSEDED` or
`REJECTED` document.

The author-controlled private `.story/ledger.json` is the trust boundary. It
has `schema_version: "1"` and a `decisions` array. Every decision has a unique
`id`, `continuity`, `snapshot`, `actor: "author"`, a UTC ISO 8601 `timestamp`
ending in `Z`, a nonempty `reason`, and one of these kinds:

- `approve_grant`: `grant` is the complete corresponding source-map grant,
  including approved aliases if present, except for `decision_ref`.
- `resolve_finding`: `finding_id` identifies the P1A.4 finding and
  `reviewed_sources` contains the exact reviewed paths, digests and ranges.

An approval and a finding resolution are separate decisions: resolving a
finding does not approve a grant. References must match the decision kind and
scope exactly. A reviewed finding releases only its verified reviewed range;
unresolved findings withhold affected keys and overlapping ranges. Missing or
stale scans, malformed records and mismatched approvals fail closed. Legacy
ranges with missing metadata require the same exact author approval and any
applicable unknown-scope finding must also be reviewed. No format check,
filename, citation ID, or model output is itself an approval or proof that
the cited prose supports a claim. This contract does not authenticate or sign
the local ledger and does not provide commands to create approvals.

`src.canon.resolve(root)` returns immutable evidence records and exclusion
counts, or raises on a blocked snapshot. Citation IDs bind continuity,
snapshot, path, source digest and range; grants sharing that identity are
deduplicated. Conflict scans cover the complete audit inventory, including
non-candidate sources, and the gate checks that inventory and the facts
sidecar against the current workspace.

## Lossless review copies

`src.bible_migrate` works on selected files only, never on a whole collection
implicitly. Create a private JSON reviewer specification under `<root>/.story/`.
List one or more root-relative source paths and their original-byte SHA-256
digests. The reviewer supplies missing metadata, heading IDs and any missing
headings; none are inferred from filenames, prose or folder names. For example:

```json
{
  "schema_version": "1",
  "documents": [{
    "path": "characters/example.md",
    "sha256": "<source SHA-256>",
    "metadata": {
      "schema_version": "1",
      "document_id": "character.example",
      "kind": "character",
      "continuity": "example.main",
      "snapshot": "release.1",
      "version": "2.0",
      "status": "DRAFT"
    },
    "heading_ids": {"8": "identity"},
    "insert_headings": [
      {"before_line": 14, "title": "Motivation", "id": "motivation"}
    ],
    "accept_unmapped": true
  }]
}
```

Replace the example paths, digest, values and original 1-based line numbers
with reviewed choices. The source in this example already declares its title.
`metadata` supplies missing fields; to review a body version or status
declaration, supply the chosen field in `metadata` even when it already exists,
and list it in `reviewed_declarations`, e.g. `["version", "status"]`. A value
that conflicts with an existing front-matter value stays pending; this tool does
not erase the old declaration. A missing H1 can be inserted with
`{"before_line": 6, "title": "Example", "level": 1}`. H2 IDs are appended to
the specified original heading lines. Insert missing H2s at reviewed boundaries,
in the required order, rather than moving or rewriting existing content.
Heading-like lines in fenced code or HTML comments are not headings; heading
instructions inside comments remain pending. A visible heading or declaration
sharing a line with an HTML comment also remains pending for review. The
emitted front matter must parse and match all proposed metadata, including
unknown fields. Flow-style headers that cannot safely accommodate added
fields, Setext headings and malformed front matter remain pending for manual
review.

The dry run changes no files. Its JSON contains a specification digest, proposed
metadata, heading changes, unmapped headings, preamble and unknown fields,
pending decisions, and a unified diff. This output can contain private text:
view it locally and keep any saved copy under the private `.story/` directory.
`accept_unmapped` is an explicit acknowledgment to retain unusual headings,
preamble and unknown fields; it does not map them into canon. Missing or invalid
metadata, conflicting declarations, unreviewed body status or version,
unsupported structures and incomplete heading requirements remain pending.
Every document in a batch must be ready before staging.

```sh
uv run --locked python -m src.bible_migrate --root PATH dry-run .story/review.json
uv run --locked python -m src.bible_migrate --root PATH stage .story/review.json \
  --run-id review-1 --spec-sha256 SPEC_DIGEST_FROM_DRY_RUN
```

The second command recomputes the proposal, requires the reviewed specification
digest and rejects changed source bytes. It creates a fresh
`.story/staging/<run-id>/files/` tree and never overwrites a run or source.
`manifest.json` is created only after the entire batch is written and verified;
a run without it is incomplete and must not be used as a completed migration.
The manifest records old and new paths, both byte digests, the specification
digest and a 1-based source-to-staged line mapping, including repeated identical
lines. All original lines survive in order; the only edits are reviewed metadata
and heading insertions and reviewed heading-ID suffixes. A failed run may leave
an incomplete directory; use a new run ID rather than treating it as complete.
Review the diff and unmapped items before staging. Staging neither transfers
grants nor changes the ledger or active snapshot; promotion is a separate
editorial process.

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
