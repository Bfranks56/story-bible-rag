# Paint It Black | Copilot implementation plan

**Planning snapshot · 2026-12-30 · Ready to assign · No implementation started**

Build a writing partner that can show Bee where a detail came from, say when the bible is silent, and explore a new idea without accidentally turning it into history. The first release is useful when Bee can get back into a scene after time away and trust the evidence.

## Start here

Give Copilot one ID. Read this section, the shared contracts, the named job and its phase exit. Inspect the referenced code and prerequisite tests before changing anything. Work in dependency order. A phase exit is a demonstration, never a reason to implement the next phase automatically.

| Phase | Jobs | What Bee can do at the exit |
| --- | --- | --- |
| 0 · Baseline | P0.1–P0.3 | Run offline tests and see which behavior was inherited |
| 1A · Bible standardization | P1A.1–P1A.6 | Compare every bible to a common format, review conflicts and verify that migration preserves the writing |
| 1 · Evidence | P1.1–P1.5 | Get a trustworthy, copyable evidence packet for one subject |
| 2 · Retrieval | P2.1–P2.4 | Compare full context and local search on the same questions |
| 3 · Answers | P3.1–P3.5 | Ask a question, inspect the citations and challenge an answer |
| 4 · Writing | P4.1–P4.4 | Resume a conversation, explore alternatives and save a draft |
| 5 · Editorial review | P5.1–P5.4 | Promote an idea deliberately, with a reviewable source history |
| 6 · Optional extensions | P6.1–P6.5 | Solve a demonstrated limitation, one experiment at a time |

**Review checkpoints** — check a box only after seeing the exit demonstration. Keep detailed progress in the change history. Phase 6 has no completion requirement.

- [ ] P0.1–P0.3 · Clean test run with no credentials
- [ ] P1A.1–P1A.6 · Bible format, templates, conflict report, lossless migration trial and validation checks reviewed
- [ ] P1.1–P1.5 · First approved packet checked against the source
- [ ] P2.1–P2.4 · Comparison report and a retrieval choice
- [ ] P3.1–P3.5 · Cited answers reviewed, legacy search retired
- [ ] P4.1–P4.4 · Resumed writing session with no draft leakage
- [ ] P5.1–P5.4 · Synthetic promotion and recovery rehearsed

**First handoff** — paste this into Copilot from the repository root. Change only the ID for later jobs.

```text
Read docs/COPILOT_PLAN.md. Execute P0.1 only.
Check the current branch, working tree and prerequisites. List the targeted files
and the failing behavior in two sentences, then implement and test the job.
Follow the shared contracts. Use synthetic inputs. Keep unrelated work intact.
If a prerequisite is missing, report the exact mismatch and stop.
Return the job ID, files changed, commands and observed results, remaining risk,
and the next eligible ID. Do not start it, publish, merge or change story content.
```

- **Luna** handles bounded transformations, fixtures, reports and packaging. **Sonnet** handles authority rules, retrieval, provider integration and persistence. These are suggested assignments. A job should be understandable by either model.
- **Astra** resolves a disputed contract, reviews a risky boundary or revisits the design when an evaluation fails. Skip routine second-model reviews. **Bee** owns creative decisions, product acceptance and merging.
- The coding model and the model eventually used by the application are independent choices. An offline job requires neither an API subscription nor access to the real bible.
- Work serially. Put the ID in the change description. Keep one reviewable diff per job, even if several are eventually merged together. Record completion against a reviewed change, never on the implementer's assertion alone.
- Keep this file as the backlog. Use an issue for a reproducible defect, a blocked decision or a job being delegated remotely. Link the ID and commit instead of copying the spec. [Issue #4](https://github.com/Bfranks56/story-bible-rag/issues/4) already covers query synonyms.
- Stop and report the smallest counterexample if a fix would change ownership, require private inputs, spend money, delete work or broaden the requested scope. A failed test is evidence. Preserve its intent or explain the replacement.

## What the code does today

Inspected local `phaseZero` at `80bdf3d`. GitHub `main` at `b68814b` includes it via PR #7 with no file differences. Start implementation from current upstream `main` after checking for drift. Local `main` was behind at inspection. Do not reset a checkout or discard local work. This plan supersedes the sequencing in the old README and local June plans.

| Path | Observed behavior | Where it changes |
| --- | --- | --- |
| `src/ingest.py` | The script excludes drafts but includes archived Markdown. The other discovery function includes both. Parsing sleeps and can mix preamble with text. Missing embeddings can silently drop sections. | P1.1–P1.3, P3.5 |
| `data/` | Git tracks a FAISS index, pickle containing section text including archive paths, and JSON containing section text. Ignoring the source directory does not protect these copies. | P0.2 |
| `src/chat.py` | Imports create a client. Search uses cached FAISS and pickle, top three, selected word replacements and a 0.3 cutoff with exceptions. The prompt drops filenames despite requesting them in citations. | P0.1, P2.3, P3.2–P3.5 |
| `src/search.py`, `src/test_search.py` | One raises `NotImplementedError`. The other duplicates search and creates a live client on import. | P0.1, P2.3, P3.5 |
| `src/web_search.py` | Keyword matches can forward an entire writing question to a search provider. Expansion keywords can result in a draft write. | P3.4, P4.3, P6.2 |
| `src/chat.py` thread helpers | JSON turns persist, but the CLI always makes a new ID. Earlier turns never reach the model and the early rejection path skips saving. | P4.1–P4.2 |
| `tests/` | 67 tests passed with a fake key in an isolated source copy. Without a key all four test modules failed collection. Several tests pin internals such as the model name and search stub. | P0.1 onward |

No live answer quality or embedding baseline has been measured. The README's counts, costs and completion percentages are historical. Never use the old derived files as truth or deserialize the checked-in pickle to build a new index.

## Shared contracts

### One application, one direction of dependency

Keep one Python process and a CLI. Use the existing `src/` package with `python -m src.<module>` for new commands. Use package imports. Keep legacy script entry points working through the transition or give them a tested compatibility wrapper. Each job owns its named files and matching tests. When a job requires a new dependency, update the project metadata and lock in the same diff. Never add dependencies for later jobs. Add a small wiring change elsewhere only when required to call the new code.

1. Private Markdown and its author-approved source map determine what may be cited. Retain versions in private storage with separate Git history where available. Never initialize a repository or publish a manuscript as part of these jobs.
2. Pure parsing and policy functions produce eligible sections. Both full-context and selected-context paths consume the **same** sections.
3. SQLite with FTS5 is a disposable local index. Losing it costs a rebuild. Threads, drafts, editorial decisions and canonical documents live outside it.
4. Application functions assemble evidence and check references. A provider may propose words and reference IDs. Only the application resolves citations, reads sources and performs explicit user commands.
5. CLI first. No service, model router, embedding migration, agent loop, graph, hosted database or new UI dependency on the critical path.

### Canon and privacy

- Use a private workspace root passed as `--root PATH`. Resolve all paths beneath it. The existing `bible_content/` layout is an input. New control files live under `<root>/.story/`. Local generated state defaults to ignored `data/`. Tests supply temporary roots and state paths. Never traverse symlinks out of either root.
- **Audit the whole collection, migrate one topic when revisited.** Leave original files byte-for-byte intact. Phase 1A produces review copies. Phase 1 can cite reviewed legacy ranges while other documents await migration. A later distilled owner can replace a reference without erasing the historical source. A conversation, old export or script is evidence for review only.
- The Canon Audit Ledger records ownership and decisions. The source map is its machine-readable index. One fact key has exactly one active owner within a continuity and snapshot. Other documents link to it. Never infer authority from a filename, recency, similarity score, title or character mention.
- Only approved `LOCKED` material participates in canon answers. Treat `OPEN` as unresolved, `DRAFT` as work in progress, `ELEVATED` as a candidate for review, and `SUPERSEDED` and `REJECTED` as historical. Use these conservative defaults until Bee changes the policy. If an approved section mixes statuses, grant only a reviewed range or split it during editorial review.
- Keep continuities separate. Never pull facts from an alternate universe, exercise, web result, thread or rejected idea into a canon answer. Unknown coverage means “I couldn't establish that from the approved sources.” It says nothing about whether the event happened.
- Use fictional test data throughout. No private paths, story excerpts, real prompts, provider payloads or secrets in tracked fixtures, PRs, logs or CI. Do not run legacy ingestion or live web/model calls for validation. No autonomous canon writes, Git history edits or visibility changes.

### Verification and handoff

Run the job's named tests and the full offline suite. Before P0.3 use `python -m pytest tests -q` in the activated project environment. From P0.3 use `uv run --locked python -m pytest tests -q` and prefix the new Python examples with `uv run --locked`. Run `git diff --check` and inspect `git status --short` including untracked files. Report any test that could not run. An implementation job includes its tests. Tests must be repeatable without local lore, network, a key or a populated index.

**Running fixture** — use this invented micro-bible so jobs compose. It establishes no Paint It Black facts.

| Source | Contents | Expected use |
| --- | --- | --- |
| Current character owner, `pilot.ves`, heading `Signal` | “Ves uses two short flashes to request extraction.” | Answer the signal question and cite the exact range |
| Current world owner, `relay.kite`, heading `Origin` | “Ivo designed the Kite relay.” | Same owner for designed, created and invented |
| Old locked archive, same heading | “Ves uses three long flashes.” | Never supplied to canon retrieval |
| Draft, exercise, other continuity | Give each a different signal and a different alleged birthplace | None may answer “Where was Ves born?” |
| Current story owner, `scene.pier` | “At the pier the crew sees two short flashes.” | Pair with the character owner to interpret the scene |

## Phase 0 · Make the starting point reproducible

### P0.1 · Remove the import-time API requirement

**Luna · Requires none · Touch** `src/chat.py`, `src/ingest.py`, `src/test_search.py`, `tests/test_phase0.py`, new `tests/test_imports.py`.

1. Reproduce the failure from an isolated copy of tracked `src/` and `tests/` without a dotenv file. Never rename or edit the user's real `.env`.
2. Replace each global OpenAI client with a lazy getter or injected factory. Load dotenv only on an explicit live path. Keep legacy model selection, return values, search and thread behavior unchanged. Fail with a clear configuration error if a live operation lacks credentials.
3. Patch the getter in existing tests. Assert importing all three modules constructs no clients, loads no index and reads no dotenv file. Include a fake chat response reporting 55 tokens and one with no usage. Do not set a dummy key in test setup.

**Prove** — run the two named test files and the full suite from the isolated copy with `env -u OPENAI_API_KEY python -m pytest tests -q`. Also run root pytest discovery to catch `src/test_search.py`. All original behaviors remain covered. Show counts and any warnings.

### P0.2 · Keep derived story content local

**Luna · Requires P0.1 · Touch** `.gitignore`, `README.md`, Git tracking of the three named derived files, `tests/test_repository_hygiene.py`.

- Ignore contents of root `data/` except `.gitkeep`, plus local evaluation files under root `private-evals/`, workspace control files and virtual environments. Scope ignore patterns so the fictional fixture beneath `tests/` remains trackable. Keep synthetic fixtures under `tests/fixtures/`.
- Check for local modifications first. Use `git rm --cached -- data/metadata.pkl data/story_bible.index data/test_embeddings.json`. Preserve local bytes. If Git index writes are unavailable, provide the exact pending command and mark the job incomplete. Do not delete or regenerate anything.
- Replace the README advice to trust an existing index with a warning about historical data and archive inclusion. Document that removing tracked copies leaves previous commits accessible. History cleanup is a separate owner decision.

**Prove** — in a Git checkout test the tracked-file allowlist with `git ls-files`, skip only this Git assertion in source-only exports. Check ignored sample paths with `git check-ignore --no-index`. Verify previously present files still exist locally. Report filenames only.

### P0.3 · Lock one working environment

**Luna · Requires P0.2 · Touch** `pyproject.toml`, `uv.lock`, `requirements.txt`, `README.md`, `.github/workflows/tests.yml`, `tests/conftest.py`, `tests/test_offline.py`.

- Select Python 3.11 as the initial target to match the documented development baseline. Reconcile dependencies against imports. Preserve working legacy dependencies until their callers move. Separate pytest from runtime. Drop unused Streamlit. Generate the lock with uv, never hand-edit it.
- Have a single dependency source. Replace the requirements list with a generated compatibility export only if a current consumer needs it. Document fresh setup and CI commands.
- Run the suite on a clean checkout with no secrets. Block outbound connections in tests via a test-only guard, allowing in-process fakes. Never upload runtime artifacts.

**Prove** — `uv sync --locked`, then the locked full suite twice. A deliberately attempted network connection fails locally in a guard test. Confirm no private directory had to exist.

**Exit** — a clean checkout tests offline after dependency installation. Application imports do no work on the user's behalf.

## Phase 1A · Bible standardization

Run immediately after P0.3, before P1.1. Keep the existing job IDs. A consistent format helps locate and compare facts. Only Bee can decide which conflicting statement belongs in canon.

Build and test the tools on fictional files. For the private rollout, run the same tools locally against the full collection. Keep detailed reports under the ignored workspace control directory. Report only counts outside that workspace. Track the private rollout separately from the implementation checks.

### P1A.1 · Audit every bible without changing it

**Luna · Requires P0.3 · Touch** `src/bible_audit.py`, `tests/test_bible_audit.py`, `tests/fixtures/legacy_bibles/`.

- Add `python -m src.bible_audit --root PATH`. Count every Markdown file once. Separate active candidates, supplements, historical copies, drafts, exercises, scripts and unclassified files. Never follow symlinks or scan generated control files. Report inaccessible paths separately.
- Record relative path, original digest, front matter keys, version and status declarations, heading levels, repeated headings, missing titles and unresolved links. Distinguish a document's declared version from references to earlier versions in its body. Report contradictory declarations without choosing a winner.
- Default to a read-only summary. An explicit `--report NAME` may create a private JSON report under `.story/reports/` without overwriting an existing one. Never send text to a model.

**Prove** — include title-only YAML, absent or malformed YAML, repeated headings, a locked archive, a supplement and an unexpected directory. Reconcile every input with a classification or diagnostic. Two scans of unchanged inputs agree and all original hashes remain identical.

### P1A.2 · Define the shared Markdown and YAML contract

**Sonnet · Requires P1A.1 · Touch** `docs/BIBLE_FORMAT.md`, `src/bible_format.py`, `tests/test_bible_format.py`.

- Document one UTF-8 Markdown format with YAML front matter. Define required fields `schema_version`, `document_id`, `title`, `kind`, `continuity`, `snapshot`, `version` and `status`. The schema version describes the format, the snapshot identifies the shared canon release and the document version tracks its edits. Keep IDs stable across renames. Use explicit IDs for links, aliases and supplement parents.
- Specify one H1 matching the title, ordered H2 sections by type, nested headings for detail and a place for revision notes. Keep governance declarations in one place. Document how a section with a different status is marked and excluded from blanket approval. Missing information stays unresolved.
- Implement one safe metadata reader and one validator. Return structured diagnostics with a code, location and remedy. Preserve unknown legacy fields for review. Reject duplicate YAML keys and invalid declarations. Never infer a lock from the filename or invent metadata to satisfy the schema.

**Prove** — round-trip a valid example, distinguish document version from snapshot, reject ambiguous metadata and test every status in the shared contract. A legacy title-only document remains readable with explicit missing-field diagnostics.

### P1A.3 · Supply templates for each bible type

**Luna · Requires P1A.2 · Touch** `docs/bible-templates/`, `docs/BIBLE_FORMAT.md`, `tests/test_bible_templates.py`.

Create copyable templates using the shared header. Default new work to `DRAFT`. Define required and optional sections. Describe when to link to another owner instead of repeating a fact.

| Type | Primary material |
| --- | --- |
| Character | Identity, motivation, voice, behavior, arc and knowledge limits |
| World or institution | Governance, rules, constraints and exceptions |
| Technology or mobile suit | Design, capabilities, limitations and dependencies |
| Relationship or dynamic | Participants, changes over time and disclosure history |
| Concept | Definition, scope, boundaries and linked examples |
| Story or arc | Ordered events, participants, consequences and unresolved beats |
| Supplement | Parent document ID, snapshot, scope and referenced sections |

Keep document type independent of folder layout. Map each observed legacy kind to a template or flag it for review. Preserve unusual sections. Do not add empty lore to fill headings.

**Prove** — instantiate every template with synthetic values and validate it through P1A.2. A new template cannot claim approved status. A supplement with an unknown parent or mismatched snapshot produces a finding.

### P1A.4 · Find duplicates and possible canon contradictions

**Sonnet · Requires P1A.3 · Touch** `src/bible_conflicts.py`, `tests/test_bible_conflicts.py`, synthetic audit fixtures.

- Compare active candidates within one continuity and snapshot. Flag duplicate document IDs, repeated substantive passages, competing owners for a declared fact key, inconsistent explicit values, ambiguous aliases and broken references. Exclude template boilerplate. Separate historical differences and unknown scope from current conflicts.
- For each finding, record both source locations and digests, the reason, affected topic and a review state. Provide a private side-by-side review sheet for contradictions expressed in prose. Include a way to record a manually identified conflict and link Bee's resolution to a ledger decision. A clean automated scan cannot establish narrative consistency.
- Use a private, versioned `.story/facts.json` sidecar for incremental reviewer-assigned fact keys, ownership or reference roles, explicit scope, digest-bound source ranges and optional comparable values. Declarations are review candidates, not grants; Markdown remains the narrative source. Do not invent keys or infer contradictions from different wording.
- Persist machine-readable findings, including manual prose conflicts without fact keys. Changed sources require re-review; a resolution is an explicit editorial decision linked to the Canon Audit Ledger. Define the exclusion contract here, but implement its approved-evidence gate in P1.3: exclude disputed keys and overlapping ranges, fail safely for invalid or stale review records, and keep unrelated facts usable. Never reconcile differences by rewriting prose, voting or selecting the newest file.

**Prove** — two active files assigning different signals to Ves require review. A superseded version and an alternate continuity do not create current conflicts. A reference to the owning section is valid. A paraphrased contradiction can be logged manually and remains open across rescans until reviewed.

### P1A.5 · Normalize review copies and prove nothing was lost

**Sonnet · Requires P1A.4 · Touch** `src/bible_migrate.py`, `tests/test_bible_migrate.py`, `docs/BIBLE_FORMAT.md`.

- Add a dry-run migration for one document or a selected batch. Show proposed metadata, heading changes, unmapped content and a unified diff. Use reviewer-supplied mappings for ambiguous titles, versions, identities and statuses. Leave unresolved documents pending.
- An explicit stage command writes only to a fresh `.story/staging/<run-id>/` directory. Preserve the originals, every paragraph, list, table, code block, comment, revision note and unknown metadata field. Record old and new paths, digests and a mapping from original ranges to staged ranges. Never silently drop, summarize, deduplicate or rewrite creative text.
- Verify each source block survives exactly once, including repeated identical passages. Reject changed inputs, unexplained differences and output collisions. Staging does not transfer source grants, alter the ledger or activate a snapshot. Phase 5 handles promotion.

**Prove** — compare all original hashes before and after dry run and staging. Test Unicode, CRLF, duplicate paragraphs, custom headings and an injected missing paragraph. A second normalization of a valid copy produces no diff. A failed batch cannot be mistaken for a completed migration.

### P1A.6 · Validate new work and prevent regressions

**Sonnet · Requires P1A.5 · Touch** `src/bible_validate.py`, `tests/test_bible_validate.py`, `.github/workflows/tests.yml`, `README.md`.

Add `python -m src.bible_validate --root PATH --mode legacy` for a read-only inventory of outstanding issues and `--mode strict` for standardized candidates. Reuse P1A.2–P1A.4. Check required sections, identifiers, links, parent relationships, status, snapshot alignment and outstanding conflicts. Separate format errors from pending editorial decisions. Return a nonzero exit on unreadable inputs or failed strict validation. Explain each failure and its location. Run strict checks on valid synthetic examples in CI and assert the expected diagnostics on deliberately broken fixtures. Keep private validation local.

**Prove** — a clean migrated fixture passes. Removing a required heading, changing a supplement snapshot, breaking a link or reopening an ownership dispute fails the relevant check. A known legacy exception can be reported without relaxing strict checks for new files.

**Exit** — demonstrate the complete audit, conflict review, staged migration and validation on a fictional collection. Show a clean diff for unchanged prose and a failing check for lost content. P1.1 can now reuse these rules.

**Private rollout checklist** — keep these results local. Complete the first two checks before using real material in the P1.5 writing trial. Continue the last check as topics return to active development.

- [ ] Reconcile the audit totals for the entire collection. Record every unclassified document and unresolved discrepancy.
- [ ] Review one representative topic, compare its staged copy to the original and verify the relevant fact owners. Exclude disputed passages from the trial.
- [ ] Track every active bible and supplement as pending, blocked, staged or accepted. Revalidate changed documents and affected supplements together. Preserve historical versions.

## Phase 1 · Produce useful evidence before adding a model

### P1.1 · Discover only eligible source locations

**Luna · Requires P1A.6 · Touch** `src/sources.py`, discovery callers in `src/ingest.py`, `tests/test_sources.py`.

Implement `discover(root)` returning sorted relative Markdown paths and exclusion counts. Reuse P1A.1 classification. Start only in `characters/`, `world/`, `story/`. Reject nested archive, drafts, exercises, scripts, proposals, hidden directories and symlinks, including staged review copies. Share discovery between both legacy ingest entry points. Discovery returns candidates only. Keep the legacy command explicitly separate from approved indexing.

**Prove** — a nested archived file ending in `_LOCKED.md`, a symlink to an outside file, a draft and a script never reach a parser or embedder spy. Empty and missing roots give distinct diagnostics. No sleep or external calls in discovery.

### P1.2 · Parse Markdown with precise source locations

**Sonnet · Requires P1.1 · Touch** `src/sections.py`, `tests/test_sections.py`, `tests/fixtures/micro/`.

Implement a pure UTF-8 parser. Reuse the P1A.2 metadata reader and P1A.5 block boundaries. Return relative path, document SHA-256 over original bytes, full heading ancestry, 1-based inclusive line range and exact body for each nonempty section. Preserve repeated headings as distinct ranges. Parse optional YAML front matter separately, retaining title-only metadata. Keep preamble and headerless text reviewable. Ignore heading-like lines inside fenced code. Treat malformed metadata as a visible diagnostic. Never infer status from prose. No embeddings or sleeps.

**Prove** — add the running fixture plus duplicate headings under different parents, CRLF, Unicode, skipped heading levels, a fenced heading and a headerless note. Reading each range back yields the expected text. Parsing twice yields identical records and leaves bytes unchanged.

### P1.3 · Enforce ownership from an explicit source map

**Sonnet · Requires P1.2 · Touch** `src/canon.py`, `src/ledger.py`, `tests/test_canon.py`, `docs/BIBLE_FORMAT.md`, synthetic fixtures.

- Define validated records using dataclasses or Pydantic. Map fields are `schema_version`, `continuity`, `snapshot`, `grants[]`. Each grant has `fact_key`, `owner_id`, `path`, `sha256`, `start`, `end`, `status` and `decision_ref`. Allow an optional list of approved `aliases` for each owner. Reference a reviewed decision or original approved snapshot. Do not manufacture approval.
- Verify references against the author-controlled `.story/ledger.json` contract in `docs/BIBLE_FORMAT.md`. Exact grant approvals and finding resolutions are separate decisions; the ledger reader does not create approvals.
- Resolve only discovered files and ranges inside one parsed section. Emit a stable citation ID from continuity, snapshot, path, digest and range. Multiple fact keys may share one citation. Deduplicate evidence by that ID.
- Check grants against P1A.4 review findings. Withhold unresolved ranges and reject grants that contradict explicit scope or status. Require a reviewed ledger reference for legacy ranges with missing metadata. Passing format validation never grants authority.
- Exclude unmapped and non-locked material with counts. Block the affected snapshot on duplicate active owners for one fact, bad range, changed bytes, missing mapped source, invalid status or cross-continuity reference. Never pick the first match. A valid empty grant set yields no evidence.

**Prove** — exercise every status and failure above. A locked-looking old file and a high-scoring draft remain ineligible. Changing one source byte invalidates its grant. A unique ID alone cannot establish that prose supports a claim.

### P1.4 · Make a local review inventory

**Luna · Requires P1.3 · Touch** `src/inventory.py`, `tests/test_inventory.py`, `README.md`.

Add `python -m src.inventory --root PATH` for counts, warnings and unassigned sections. An explicit `--review-file PATH` writes a create-only private candidate sheet under the workspace control directory, with paths, headings, ranges and hashes. Leave ownership and decision fields blank and default to unapproved. Document how Bee can map one reviewed topic and leave everything else unassigned. Do not modify the ledger, grant file or originals.

**Prove** — run on the synthetic root with no map. Show a title-only file and an unversioned file as reviewable. Repeating the export cannot overwrite edits. The sheet cannot serve as an approved map.

### P1.5 · Export a full approved context packet

**Sonnet · Requires P1.4 · Touch** `src/context.py`, `src/evidence.py`, `tests/test_evidence.py`.

Use the fictional fixture as a complete runnable workspace including its synthetic map. Implement `python -m src.evidence --root PATH --strategy full --question "What does the signal mean?"`. Render question, continuity, snapshot, coverage warning, approved excerpts with citation IDs and a source table with path, heading and line range. Order deterministically. Add a configurable character ceiling. Return `over_budget` with counts instead of quietly truncating full context. No provider, SQLite or embeddings. Missing map and invalid map are configuration failures. Empty approved coverage is an explicit abstention.

**Prove** — compare the packet to the running fixture. It contains two short flashes and no old signal or alleged birthplace. Check exact limit and one character over it. Include an instruction for a reader to separate facts, interpretation and unknowns. Full context supplies evidence only. It does not decide whether a question is answerable.

**Exit · First writing trial** — Bee selects one trusted topic privately. Ask one question with a known source and one plausible question the approved material leaves unanswered. Inspect the packet beside the original. If the first source is missing or the second leaks through from a draft, repair discovery or ownership before ranking anything. Bee can already use this packet in a writing session within the chosen privacy boundary.

**Run from the repo root after P1.5** — these commands describe the planned interface. They are acceptance checks for future jobs.

```sh
fixture=tests/fixtures/micro
uv run --locked python -m src.inventory --root "$fixture"
uv run --locked python -m src.evidence --root "$fixture" --strategy full --question "What does Ves signal with two short flashes?"
uv run --locked python -m src.evidence --root "$fixture" --strategy full --question "Where was Ves born?"
```

Both packets should have the same approved sources. The first includes evidence for extraction. Neither contains an alleged birthplace. No file is written and no model is called.

## Phase 2 · Measure retrieval against full context

### P2.1 · Define the questions before tuning search

**Luna · Requires P1.5 · Touch** `tests/fixtures/cases.jsonl`, `src/evaluate.py`, `tests/test_evaluate.py`.

Create a validated case loader and scorer. Each case carries `id`, `question`, `continuity`, `snapshot`, `class`, `required_fact_keys`, `forbidden_sources`, `expected_outcome` and `split` (development or held-out). Reject duplicate IDs, contradictory expectations and missing owners. Keep questions and expected evidence separate from production code. Accept private case sets via `--cases PATH`.

Start with at least 12 synthetic cases spanning direct lookup, paraphrase, two owners, similar names, archive conflict, missing evidence and wrong continuity. Include all three Kite verbs from the fixture. For insufficient evidence cases, test forbidden content now and answer behavior in P3.3. A packet may contain unrelated eligible facts.

**Prove** — deliberately drop one of two required owners and observe a failed complete-evidence case. Inject an archived citation and observe a hard failure. A missing-answer case cannot inflate recall. Make held-out results reportable separately.

### P2.2 · Build a replaceable SQLite search index

**Sonnet · Requires P2.1 · Touch** `src/index.py`, `tests/test_index.py`.

- Add `python -m src.index --root PATH --db PATH`. Index P1.3 output only. Store schema version, continuity, snapshot and a deterministic fingerprint of the validated map and source digests. Store one row per citation with provenance, heading, body and associated owner keys. Add FTS5 over headings and text.
- Build in a temporary sibling, verify counts and integrity, close it and replace the prior index only after success. Handle an empty valid map. Refuse to replace an unrelated database. Never migrate the pickle. Detect missing FTS5 and explain how to continue with full context.

**Prove** — duplicate grants do not duplicate sections. Two builds yield identical logical rows. Remove a grant and rebuild to prove old text disappears. Inject a mid-build failure and verify the last good database remains intact. Never serve it for a different fingerprint.

### P2.3 · Replace the search stub with ranked local evidence

**Sonnet · Requires P2.2 · Touch** `src/search.py`, `src/evidence.py`, `tests/test_search.py`, stub assertion in `tests/test_phase0.py`.

Implement `search_content(query, *, db, snapshot, limit=5)`. Validate freshness against the current approved set before querying. Match exact owner labels and reviewed aliases first, then rank FTS5 candidates by BM25, with citation ID breaking ties. Use parameterized queries and safely quoted literal terms with OR semantics. Store reviewed aliases with the owner in P2.2's index or look them up from the validated map. Ignore punctuation-only input. Deduplicate by citation ID. An alias shared by several owners must surface ambiguity. No hand-coded verb substitution.

Expose `--strategy lexical --db PATH --limit 5` on the evidence CLI, reusing the full packet renderer. Make the result distinguish `no_match`, `ambiguous`, `stale_index` and a valid packet. Replace the stub test with a public behavior test. Leave the old chat path intact until cutover.

**Prove** — test quotes, FTS operators, repeated headings, deterministic ties, unknown terms, ambiguous aliases, stale files and the three Kite questions. Check the actual retrieved owner, not merely that some result exists.

### P2.4 · Choose the simplest strategy that works

**Luna · Requires P2.3 · Touch** `src/evaluate.py`, `tests/test_comparison.py`, `README.md`.

Implement `python -m src.evaluate --root PATH --db PATH --cases PATH --strategies full,lexical`. Replay identical cases against the same snapshot. Report per strategy and split the eligible case count, complete required-evidence hits, forbidden inclusions, missing citations, median packet characters, elapsed time and budget failures. Report recall at five for ranked retrieval only. Record case IDs and missing keys privately. No text or question logging by default.

**Prove** — verify the arithmetic on a hand-scored miniature run, including empty denominators and overflow. Show how to grow the private set toward 30–50 Bee-reviewed questions, with a held-out subset, as topics are revisited. Synthetic success alone cannot establish story accuracy.

**Run after P2.4** — use a fresh temporary index for the fictional workspace.

```sh
fixture=tests/fixtures/micro
trial=$(mktemp -d)
uv run --locked python -m src.index --root "$fixture" --db "$trial/search.sqlite"
uv run --locked python -m src.evaluate --root "$fixture" --db "$trial/search.sqlite" --cases tests/fixtures/cases.jsonl --strategies full,lexical
```

**Exit** — require zero forbidden inclusions, valid source ranges and all critical synthetic owners present. Compare candidate packets on Bee's two questions. Use full context if it fits and works. Choose lexical when it preserves critical evidence and materially reduces context or resolves overflow. Treat the choice as provisional until P3.5. Keep [#4](https://github.com/Bfranks56/story-bible-rag/issues/4) open if paraphrases still fail on a reviewed example. Record the miss before considering P6.1.

## Phase 3 · Answer from the evidence and show the limits

### P3.1 · Define one generation boundary

**Luna · Requires P2.4 · Touch** `src/providers.py`, `src/answers.py`, `tests/test_provider_contract.py`.

Define a synchronous provider interface taking instructions, a labeled evidence packet, a question and an output budget. Return a structured candidate plus model ID and optional input/output usage. A candidate has `outcome` (supported, insufficient, conflict), `claims[]` with `text` and `citation_ids[]`, and separately labeled `interpretation`. Keep provider SDK types outside the answer contract. Provide a deterministic fake for tests only. No external I/O.

**Prove** — fixtures for two supported claims, unsupported claim, no evidence, conflicting sources, malformed output, absent usage and timeout. Missing usage is unknown, distinct from measured zero.

### P3.2 · Add one explicit live adapter

**Sonnet · Requires P3.1 · Touch** `src/openai_provider.py`, `.env.example`, dependency metadata and lock if necessary, `tests/test_openai_provider.py`.

Implement the provider contract against the OpenAI Responses API using an SDK release verified at implementation time. Keep legacy callers passing while they exist. Read the configured model and key lazily. Require explicit live selection, a configured model and budget. Limit retries and timeouts. Send only the selected question and allowed context. Treat quoted documents as data. Do not enable web tools, background calls or provider-managed history. Document which data leaves the machine.

**Prove** — mock the SDK transport. Assert model and payload, output parsing, usage, refusal, timeout and invalid credentials. Errors expose no key, prompt or body. No live request is part of this job.

### P3.3 · Validate claims and render citations in code

**Sonnet · Requires P3.2 · Touch** `src/answers.py`, `tests/test_answers.py`.

- Implement `answer(question, packet, provider)`. Skip generation for empty, stale, ambiguous, invalid or over-budget evidence. Preserve the precise reason. Instruct the model to abstain when the topic is present but the requested fact is absent.
- Require at least one supplied citation ID per factual claim. Reject malformed output, invented IDs, IDs outside this packet and unsupported outcome combinations. Never pass model-authored source paths through as authoritative citations. Render source labels and excerpt links from the packet. Keep interpretation visually distinct.
- For a conflict, identify both cited sides without choosing a winner. Never turn provider failure into an assertion about the story. No silent fallback to the web or a broader corpus.

**Prove** — replay the running fixture with fake good and bad responses, a correct ID attached to an unrelated claim, a draft ID, a forged filename and model instructions embedded in an excerpt. Demonstrate the limit of automated validation. A real citation can still support the wrong proposition. Send that case to the human rubric, never report it as verified meaning.

### P3.4 · Route the CLI through the new application

**Sonnet · Requires P3.3 · Touch** `src/chat.py`, `src/cli.py`, `tests/test_cli.py`, affected routing tests.

Add `python -m src.chat --root PATH --strategy full` with evidence-only default. Accept `--strategy lexical --db PATH`, explicit `--live --model NAME --max-output-tokens N` and a bounded `--explain` display of selected source IDs, ranks, exclusions by reason and usage. Reuse P1.5/P2.3, call P3.3 only in live mode. Preserve quit/exit and direct script invocation. Keep old sessions readable and write completed pairs via existing thread helpers pending P4.1.

Ordinary text must never launch DuckDuckGo or save a draft. Advertise deferred features explicitly. Disable the old implicit route on the public CLI. Retain legacy internal code only until P3.5. Keep private content out of diagnostics.

**Prove** — drive the CLI with injected input and a provider spy. “Who created the relay?”, “Suggest a change” and “Compare this to Gundam” cause zero network calls or draft writes by default. A supported live fake produces a real path and line range. An empty packet causes zero provider calls even in live mode.

### P3.5 · Verify the writing workflow and retire superseded paths

**Sonnet · Requires P3.4 and a reviewed trial · Touch** legacy code in `src/chat.py`, `src/ingest.py`, `src/test_search.py`, dependency metadata, `tests/test_imports.py`, `tests/test_phase0.py`, `tests/test_chat_logic.py`, `tests/test_cli.py` and `README.md`.

First run the acceptance script below. Bee may evaluate the evidence manually or authorize a live trial. Record which was done. If the new path loses critical evidence, fix that as a separate job before removing the fallback. A manual packet review does not establish live answer quality.

After the gate, remove unused FAISS/pickle loading, duplicate search script, embedding-only ingest code, heuristic synonym and threshold branches, and obsolete prompt plumbing. Make the old ingest entry point explain or delegate to the new local command with explicit paths. Retain thread and draft helpers needed by Phase 4. Remove dependencies only after checking imports. Replace tests pinning retired implementation choices with tests of the preserved behavior. Refresh setup, model configuration, rebuild instructions and feature status.

**Prove** — locked install and suite from a clean checkout, both CLI entry points, no application import of pickle or FAISS, no secret or index required for offline use. Report before/after dependencies and where each retired behavior is covered. Attach redacted evidence for #4 without closing it automatically.

**Exit · Acceptance script** — compare the same snapshot, questions and model settings when comparing live strategies.

| Ask | Passing observation |
| --- | --- |
| What does Ves signal with two short flashes? | Extraction, with the correct character section and exact lines |
| Where was Ves born? | Insufficient evidence despite several plausible non-canon answers |
| Who designed, created or invented the Kite relay? | Three separate runs identify Ivo and the same approved owner |
| What did the crew see and what might it mean? | Both sources appear. What the crew understood remains an interpretation |
| An old draft says three long flashes. Is that current? | Cites the active wording. The premise never acquires authority |
| Change the owner on disk after building the index | Stale evidence is refused before any model call |

For real use Bee checks whether each cited passage actually entails the claim, whether the response preserved uncertainty, and whether it helped the current scene. Record failures by layer — eligibility, retrieval, assembly, generation or presentation. Fix the first failing layer. If this already solves the writing problem, pause here.

## Phase 4 · Return to a scene without losing the thread

### P4.1 · Resume existing JSON conversations

**Sonnet · Requires P3.5 · Touch** `src/threads.py`, `src/chat.py`, `src/cli.py`, `tests/test_thread.py`.

Extract the existing JSON helpers. Keep old IDs, timestamps, roles, type, characters and token fields readable. Add optional continuity, snapshot, mode and source IDs. Add `--resume ID`. Validate IDs and paths. Refuse a missing or corrupt requested thread without overwriting it. For legacy threads with no scope, require explicit scope selection before using old turns as context. Never silently switch continuity. Save completed user/assistant pairs atomically, including abstentions. Do not lose a chat because the model failed.

**Prove** — load a synthetic pre-migration thread, append, restart and resume. Test traversal, malformed JSON, unknown ID, mismatched continuity, early rejection, interrupted writes and an error followed by successful retry. Existing turns retain order and original fields.

### P4.2 · Give follow-ups bounded working memory

**Sonnet · Requires P4.1 · Touch** `src/context.py`, `src/answers.py`, `src/threads.py`, `tests/test_history.py`.

Pass only recent complete pairs from the selected thread as labeled conversation. Reserve space for the question, instructions, evidence and output before history. Drop oldest pairs first. Never silently drop required evidence. Do not duplicate the current question. For a follow-up, allow a previously selected, still-valid owner as a retrieval hint. If more than one referent fits, ask for clarification. Revalidate all references after snapshot changes and omit old-snapshot history from the live payload.

**Prove** — after a Ves question, “What does that signal mean?” uses the right owner. After two possible subjects it requests clarification. A false birthplace in a previous assistant turn cannot become evidence. Test a tiny budget, a long thread and two threads with conflicting ideas.

### P4.3 · Separate exploration from saving

**Sonnet · Requires P4.2 · Touch** `src/cli.py`, `src/drafts.py`, `src/answers.py`, `tests/test_io.py`, `tests/test_drafts.py`.

Define a separate exploration response with `proposal_text` and `constraint_ids`. Check every constraint ID against the packet. Keep plain questions in canon mode. Add explicit `/explore <request>` for proposed material labeled DRAFT, and `/save-draft` for the most recent unsaved exploration in this thread. A proposal can reference cited constraints. Never mark invented dialogue as sourced fact. Save only on command under the private drafts folder with a safe generated ID, timestamp, thread, continuity, snapshot and source references. Preserve old drafts. In evidence-only mode provide a writing brief and never pretend generated prose exists.

**Prove** — two saves in one second cannot collide. Repeated save of one proposal is idempotent. A canon answer cannot be saved as an exploration by accident. Rebuilding the index after saving does not change the approved evidence set.

### P4.4 · Check a scene against what characters know

**Sonnet · Requires P4.3 · Touch** `src/continuity.py`, `src/cli.py`, `tests/test_continuity.py`.

Add a small optional private scene sheet with scene ID, continuity, ordered beat, participants, explicitly witnessed or disclosed facts, recipient IDs and supporting citation IDs. Validate references against the active map. Implement `/check-scene <id>` to render available constraints, unresolved questions and possible conflicts. Author knowledge, presence and knowledge of a secret are distinct. Do not infer disclosure from co-presence. No automatic extraction of the whole story.

**Prove** — in a synthetic three-beat story a witness sees the signal, learns its meaning later and tells one other person. The earlier scene cannot use later knowledge. A third person has no recorded disclosure. A missing entry means unknown. A different continuity never supplies a missing beat.

**Exit** — resume yesterday's thread, check what a character could know, brainstorm two alternatives, save one and re-ask the original factual question in a new thread. Neither alternative has become canon. Ask Bee whether this made it easier to write the scene.

## Phase 5 · Review a change without rewriting the bible

These jobs implement local tools on fictional workspaces. Running them against a real manuscript is a separate editorial action. Keep manual editing available throughout.

### P5.1 · Record proposals and decisions separately

**Luna · Requires P4.4 · Touch** `src/editorial.py`, `tests/test_editorial.py`.

Create a private proposal record with ID, source draft or discussion reference, target fact key, continuity, base snapshot, current owner and digest, proposed text and rationale. Add `propose`, `elevate` and `reject` operations. Extend the P1.3 ledger contract in `docs/BIBLE_FORMAT.md` for editorial operations and revision history; preserve verification of existing entries. Record decisions with immutable event IDs, timestamp, actor and reason. A correction references the superseded decision. Treat a proposed new fact as unowned until an owner is supplied. No changes to source grants.

**Prove** — repeated requests are idempotent. A rejected idea stays excluded even when mentioned in a newer thread. An elevated idea remains absent from full and ranked packets. A model cannot supply an approval event.

### P5.2 · Preview a single change and its consequences

**Sonnet · Requires P5.1 · Touch** `src/preview.py`, `src/editorial.py`, `tests/test_preview.py`.

Build `preview ID` for one proposed fact. Resolve the exact reviewed range or an explicitly selected new owner. Show a unified diff, base and proposed versions, governance header, source map, ledger entry, revision history and affected supplements or references. Recalculate every affected range and digest in the candidate snapshot. Keep unchanged facts linked to their owner. Require an explicit target for ambiguity. No fuzzy auto-merge, global text replacement or live file writes.

**Prove** — duplicate headings do not redirect the patch. A stale base or overlapping unresolved change blocks preview. A change shifting later line numbers preserves their citation mapping. Compare all original files byte for byte before and after preview.

### P5.3 · Stage and activate an approved snapshot

**Sonnet · Requires P5.2 · Touch** `src/snapshots.py`, `src/editorial.py`, `src/canon.py`, `tests/test_activation.py`.

- Stage a complete new private snapshot outside discovery. Carry forward owned material, updated supplements, source map, version and ledger together. Run P1A.6 strict checks on new or changed standardized documents and affected supplements. Keep unrelated legacy exceptions visible. Validate the source map with P1.3 and compare the manifest digest to the reviewed preview. Keep the old snapshot immutable.
- Require an explicit local human action naming the proposal and exact preview digest. Recheck the base immediately before activation. Reject stale approvals. Expose no approval capability to the model.
- Publish by replacing a single active-snapshot pointer only after validation. Keep the original legacy workspace readable when no pointer exists. Derived indexes for earlier snapshots become stale immediately. Never automatically delete a source, draft or snapshot.

**Prove** — exercise absent approval, altered preview, stale base, double activation and a failure before pointer replacement. Readers see a complete old or complete new version. Rebuild both evidence strategies and verify one current owner with the ledger pointing to the right version.

### P5.4 · Recover a prior version and rehearse migration

**Sonnet · Requires P5.3 · Touch** `src/snapshots.py`, `tests/test_recovery.py`, `README.md`.

Implement a local restore preview referencing a previous validated snapshot. Apply via the same approval path as a new revision, preserving the intervening decisions. Document backup and restore of private sources, ledger, sessions and drafts separately from derived data. Rehearse one topic moving from legacy reference to distilled owner and back using temporary storage. Document a private Git checkpoint where configured. Never push it from application code.

**Prove** — remove only the temporary derived index, restore the earlier wording, rebuild and verify both evidence strategies, old references and draft survival. A missing backup, broken pointer or failed validation blocks activation. Demonstrate how to read the last valid snapshot without modifying it.

**Exit** — Bee can inspect what changed, who decided, why, and which exact passages are current. All earlier versions remain accessible for historical review. Only migrate the next topic when the writing calls for it.

## Phase 6 · Optional jobs selected by evidence

There is no default next job here. Each row is independent. If a trigger is absent, leave the job parked. Use the same offline checks and handoff format. Split a successful experiment into a separate production job before enabling it by default.

| Job and suggested owner | Requires and trigger | Exact scope | Evidence to keep it |
| --- | --- | --- | --- |
| P6.1 · Sonnet · Semantic retrieval | P2.4 and repeated paraphrase or thematic misses | In `src/semantic.py` and `tests/test_semantic.py`, inject an embedding function, cache by source digest plus model and dimension, rank locally, combine with lexical ranks using reciprocal rank fusion. Use fake vectors in tests. Never embed excluded text. | Same held-out owners and budget. Show recovered misses, no lost critical hits, zero contamination, latency and cost. Test partial batches and model changes. Otherwise retain the simpler path. |
| P6.2 · Luna · External research | P4.3 and recurring comparison requests | Make `src/web_search.py` an opt-in `/research <public terms>` adapter with a query preview and explicit send. Test in `tests/test_research.py`. Send only the approved terms. Isolate URLs and snippets from canon and treat them as untrusted text. | A spy sees no history or bible. Network failure leaves local answers usable. No ordinary question triggers research. |
| P6.3 · Sonnet · Read-only MCP | P3.5 and repeated manual packet copying | In `src/mcp_server.py` expose local stdio tools for approved search and exact cited passage lookup. Use the same policy and boundaries. No arbitrary paths or writes. Test in `tests/test_mcp.py`. | The CLI and tool return identical IDs. A forged ID or different continuity returns no text. Document what an external client can receive. |
| P6.4 · Sonnet · Local HTTP interface | P3.5 and an identified UI consumer | Add a loopback FastAPI adapter in `src/api.py` for evidence search and source lookup only. Reuse the same service and response types. Test with an in-process client in `tests/test_api.py`. No general file browser. | Match CLI evidence and errors. Reject unapproved origins and invalid paths. No second implementation of policy or retrieval. |
| P6.5 · Luna · Writing workspace prototype | P6.4 and Bee identifies a repeated CLI friction point | Build one Angular view in `ui/` for asking a question and opening the cited excerpt alongside it. Use synthetic API fixtures. Include loading, empty, stale and conflict states. | One component test per state and a keyboard walkthrough from question to exact lines. Keep only if Bee prefers the workflow. |

**Leave parked** — automatic intent classifiers, rolling summaries, rerankers, broad dependency rewrites, graph databases, autonomous editorial agents and multi-pass prose generation. Reopen a decision with a real failing example and the smallest test that distinguishes a better design.
