# Black Horizon AI Story Collaborator

## Local bible validation

Validate a private collection locally without changing it:

```sh
uv run --locked python -m src.bible_validate --root PATH --mode legacy
uv run --locked python -m src.bible_validate --root PATH --mode strict
```

Legacy mode inventories format issues and pending editorial decisions without
failing for those findings. Strict mode checks every Markdown file under the
selected root, so point it at a complete standardized candidate collection,
including its parents and links; legacy exceptions are not exemptions in strict
mode. Both modes return nonzero for unreadable inputs, and strict also returns
nonzero for format issues or unresolved reviews. The JSON output contains local
paths and potentially private details; keep it private. The checks do not
establish canon approval or prove narrative consistency. See
[the bible format](docs/BIBLE_FORMAT.md) for the contract and conflict review.

## Local review inventory

Inventory discovered candidates without modifying the collection:

```sh
uv run --locked python -m src.inventory --root PATH
uv run --locked python -m src.inventory --root PATH --review-file .story/candidates.json
```

The JSON output lists counts, discovery exclusions, metadata warnings and
unassigned ranges with their paths, heading ancestry, inclusive line ranges and
original-byte SHA-256 hashes. "Unassigned" here means not covered by eligible
approved evidence: it also includes non-locked or disputed ranges, even if a
grant exists. A missing map leaves all sections unassigned; an invalid or stale
map is an error, not an empty inventory. Outputs may contain private paths and
headings; keep both terminal output and the candidate sheet private.

The optional sheet is created only under `PATH/.story/`, with owner-only file
permissions, and never overwrites an existing file. Relative review paths are
relative to the workspace root; any intermediate directories must already
exist. It contains no source text, has blank ownership and decision fields,
and is explicitly unapproved. It is not a source map and cannot grant authority.
Originals, source map and ledger are not changed.

To map one topic, inspect its indicated source lines and current hash, decide
the exact fact key, owner, continuity, snapshot and status, and complete any
applicable conflict review. Record the author's explicit matching grant decision
in the private ledger and add only that reviewed grant to the private source
map according to [the ownership and ledger contract](docs/BIBLE_FORMAT.md#source-ownership-and-the-decision-ledger).
Legacy or disputed material also requires applicable finding resolutions;
approval alone does not release a withheld range. Leave all other candidates
out of the map and rerun the inventory. No filename or candidate sheet is an
approval; editing these author-controlled records is a separate manual action.

## Approved evidence packet

Export the complete approved evidence for a question without a model or index:

```sh
uv run --locked python -m src.evidence --root PATH --strategy full --question "What does the signal mean?"
```

The packet contains all eligible approved excerpts, not a relevance ranking or
an answerability judgment. Citations identify source ranges, not proof that a
claim is supported. The question and excerpts are fenced separately to keep
their Markdown from changing the packet's structure. Coverage can be incomplete,
and an empty approved set produces an abstention. A missing, invalid, or stale
map is an error. Packet output can contain private text and paths; keep it within
your chosen privacy boundary. No file is written.

`--max-chars N` sets the ceiling (default 100,000 Unicode characters, including
the packet's final newline). If the complete packet exceeds it, the command
returns exit code 1 and JSON counts with status `over_budget` instead of a
truncated packet. Configuration errors return exit code 2.

An intelligent story development assistant that combines Retrieval-Augmented Generation (RAG) with web research to support creative collaboration on the Black Horizon / Paint It Black series. Evolved from a simple RAG system into a full AI collaborator that maintains canon fidelity while providing research-augmented creative support.

## Problem Solved
Traditional chat models lose context in extended story development sessions, leading to:

- Personality layer overwrites
- Context window overflow  
- Canon contradictions and lore inconsistencies
- Inability to research genre conventions and inspirations

This AI collaborator provides persistent, searchable memory of version-locked story bible content (v1.10.1 [LOCKED]) while intelligently augmenting responses with relevant external research when needed.

## Current Status - AI STORY COLLABORATOR (65% Complete)

**Core Functionality**
- **Hybrid search system**: Story bible RAG + intelligent web research
- **Context-aware routing**: Automatically detects when queries need external research  
- **Multi-source responses**: Combines internal canon with genre research seamlessly
- **Professional voice**: Conversational, knowledgeable creative partner with natural language
- **Source attribution**: Bold citations with clear formatting `**[filename | section]:**` 
- **Content generation**: AI can create new story bible sections and save drafts
- **Character-aware drafts**: Auto-detects character focus and names draft files accordingly
- **Intelligent content detection**: Automatically recognizes expansion/suggestion requests
- **Relevance filtering**: Keeps conversations focused on Black Horizon story bible content
- **Meta-conversation support**: Handles thematic discussions and external comparisons
- **Draft management**: Auto-saves generated content to `bible_content/drafts/`
- **Thread persistence**: Conversations saved to `data/threads/` as JSON; each session prints a thread ID for resuming later
- **Token tracking**: `usage.total_tokens` captured per turn, stored in thread history (prerequisite for Phase 4 budget monitoring)
- **FAISS index cached in memory**: Index loaded once per process, not per query

**Technical Implementation**
- **File ingestion**: 313 story bible sections indexed in FAISS vector database
- **Vector embeddings**: OpenAI text-embedding-3-small with cosine similarity search
- **Interactive collaboration**: Research-augmented story development assistant
- **Query cost**: ~$0.0012 per query with current single-stage retrieval

**Current Limitations**
- **Limited retrieval**: Only top 3 chunks (k=3) with 0.3 similarity threshold  
- **Single-stage search**: Pure vector similarity without intelligent ranking
- **Synonym problems**: "created" vs "designed" don't match well
- **Nuance issues**: Misses thematic connections between related sections

## Development Roadmap

**Phase 0 — Pre-Flight Fixes** ✅ Complete *(June 2026)*
- Fixed `ingest.py` scope bug: `embeddings` was referenced outside its guard block, raising `TypeError` when the API returned `None`
- Added `MODEL = "gpt-4o-mini"` module-level constant; `_call_openai_chat` now uses it
- `_call_openai_chat` returns `(content, tokens)` tuple; `tokens` is wired from `response.usage.total_tokens` into every `_make_turn` call
- `search.py` stub replaced with `NotImplementedError` pointing to `chat.py`; ready for Phase 4 migration
- FAISS index cached at module level (`_INDEX`/`_METADATA`): one disk read per process instead of one per query
- Removed unused `pandas` dependency

**Thread Persistence** ✅ Complete *(June 2026)*
- Conversations saved to `data/threads/<id>.json`
- Thread ID printed at session start for resuming later
- Full turn history with role, type, characters, and timestamp

**Intent Classification - Priority 1**
- Replace keyword-based routing with a single LLM classifier call
- Four intents: `story_query`, `web_research`, `expansion_request`, `off_topic`
- Adds retrieval logging with similarity scores

**Bible Update Automation - Priority 2**
- Semantic matching of drafts to target bible sections
- Code-review style diff preview before any file write
- Version bumping, archive, and re-ingest on approval

**Two-Stage Retrieval - Priority 3**  
- **Stage 1**: FAISS search for top 15 candidates (cast wide net)
- **Stage 2**: GPT-4o-mini ranks candidates and selects top 5-7 most relevant
- Solves synonym matching, improves thematic understanding, filters noise
- Combines fast vector search with smart semantic ranking
- **Cost impact**: ~$0.0025 per query (2x increase for intelligent filtering)

### Optional Future Features

**Rolling Summary**
- Auto-compress conversation history every 5 messages
- Prevents token overflow in long story development sessions
- Maintains recent detail plus summarized older content

**Entity Tracking**
- Track characters/concepts discussed per thread
- Enable cross-thread references and knowledge graph
- Build story development context across conversations

**Multi-Stage Pipeline**
- Upgrade from single-pass to Plan → Draft → Critique → Revise workflow
- Higher quality expansions at 3.5x cost increase
- Professional-grade content generation

**Mode System**
- Command shortcuts: `/outline`, `/tldr`, `/polish`, `/brainstorm`
- Different thinking modes and response styles

## Architecture

**File Structure:**

```text
src/
├── ingest.py      - Parses markdown files, creates embeddings, builds FAISS index
├── chat.py        - AI collaborator: hybrid search + content generation + draft saving
├── web_search.py  - DuckDuckGo integration for external research
├── search.py      - Standalone search interface (template)  
├── test_search.py - Search functionality testing utilities
└── __init__.py    
tests/
├── test_thread.py     - Thread persistence unit tests
├── test_chat_logic.py - Pure logic helper unit tests
└── test_io.py         - File I/O and web search unit tests
bible_content/
├── characters/    - Character bible files (v1.10.1 LOCKED)
├── world/         - World-building files (v1.10.1 LOCKED)  
├── story/         - Story/plot files (v1.10.1 LOCKED)
├── drafts/        - AI-generated content drafts with timestamps
└── archive/       - Previous versions and archived content
data/
├── story_bible.index  - FAISS vector database
├── metadata.pkl       - Section metadata
├── test_embeddings.json
└── threads/           - Persisted conversation threads (JSON, one file per session)
```

**Note**: The `bible_content/` directory contains proprietary story bible files for the Black Horizon series and is not included in this repository to protect intellectual property. Users should populate this directory with their own markdown files for the system to ingest and process.

**Version Management**: Current files are v1.10.1 LOCKED. Previous versions are archived in `bible_content/archive/` with organized subdirectories for characters, story, and world content.

- **Hybrid Search**: Story bible RAG + web research via DuckDuckGo
- **Intelligent Routing**: Context-aware query classification and content generation detection
**Technical Implementation:**

- **Development Environment**: Python 3.11
- **Vector Search**: FAISS CPU with cosine similarity (313 indexed sections)
- **Embeddings**: OpenAI text-embedding-3-small  
- **AI Model**: OpenAI GPT-4o-mini with optimized context injection
- **Hybrid Search**: Story bible RAG + web research via DuckDuckGo
- **Intelligent Routing**: Context-aware query classification and content generation detection
- **Content Generation**: AI-powered story bible expansion with character-aware draft management
- **Relevance Filtering**: Similarity score thresholds with meta-conversation detection
- **Voice & Style**: Refined system prompts for natural, professional collaboration
- **Source Attribution**: Professional citation formatting with bold headers
- **Code Architecture**: DRY principles with helper functions and constants (270+ lines in `src/chat.py`)
- **Parsing**: Header-based chunking of markdown files
- **Draft System**: Character-aware timestamped auto-saving of generated content
- **Cost Efficiency**: ~$0.0012 per query (current), ~$0.0025 with two-stage retrieval

## Dependencies

- **Core AI**: OpenAI API (v1.51.0) for embeddings and chat completion  
- **Vector Search**: FAISS CPU (v1.12.0) for semantic similarity search
- **Web Research**: DuckDuckGo Search (v3.9.6+) for external context
- **File Processing**: python-frontmatter (v1.0.0) for markdown parsing
- **Environment**: python-dotenv (v1.0.0) for configuration management
- **HTTP**: httpx (v0.27.0) for async web requests
- **Data**: numpy (v1.26.0+) for data handling

## Installation & Usage

### Prerequisites
- Python 3.11 and [uv](https://docs.astral.sh/uv/getting-started/installation/)
- An OpenAI API key with access to `gpt-4o-mini` and `text-embedding-3-small` only for live operations
- No credentials, private story files, or network access are needed to run tests after installation

### Setup

**1. Clone and navigate to the project**
```bash
git clone <repository-url>
cd story-bible-rag
```

**2. Install the locked dependencies**
```bash
uv sync --locked
```
The project metadata in `pyproject.toml` is the dependency source and `uv.lock`
records resolved versions. The default development group includes pytest.

**3. Run the offline test suite**
```bash
uv run --locked python -m pytest tests -q
```
CI runs the same sync and test commands on Python 3.11. The test-only socket
guard blocks ordinary Python socket connections and name lookups in the pytest
process; it is not an OS-level sandbox and does not guard subprocesses. Tests use
synthetic inputs and do not require private directories.

**4. Create a `.env` file in the project root** *(only needed to run the agent)*
```bash
touch .env
```
Add your own OpenAI API key (never commit this file):
```
OPENAI_API_KEY=sk-...
```
You'll need an OpenAI account with access to `gpt-4o-mini` and `text-embedding-3-small`. The key is yours — this repo does not provide one.

**5. Populate `bible_content/` with your markdown files**
```
bible_content/
├── characters/   ← character bible .md files
├── world/        ← worldbuilding .md files
└── story/        ← story/plot .md files
```
Drafts and archive folders are managed automatically — don't add content there manually.

**6. Build a legacy FAISS index** (run from project root, not from `src/`)
```bash
uv run --locked python src/ingest.py
```
This legacy command discovers candidates only under `characters/`, `world/`, and
`story/`, excluding historical, draft, exercise, script, proposal, hidden and
staged review paths and symlinks. It then generates embeddings and writes
`data/story_bible.index` + `data/metadata.pkl`. Pass `--root PATH` to select
another source collection. **Candidates are not approved canon:** this is not
approved indexing and does not check the source map or section status.
Excluded roots and paths beneath recognizable collections are rejected using
the same rules. Collections are recognized by source directories or `.story`.
**Cost:** ~$0.01–0.02 for a full ingest at current bible size.  
**Warning:** An existing index and its metadata may contain historical story data,
including archived content from older ingestion runs. Do not assume an existing
index reflects only current canon. Derived
files in `data/` and local evaluations in `private-evals/` are kept local.
Removing previously tracked copies from the current Git index does not remove
them from earlier commits; history cleanup is a separate owner decision.

**7. Start the chat interface**
```bash
uv run --locked python src/chat.py
```
A thread ID is printed at startup. Save it to resume the same conversation in a future session. Type `quit` to exit.

Configuration is loaded when an
OpenAI operation is first attempted; without a key, that operation reports an error.

### Re-ingest (when to run `ingest.py` again)
- After adding new files to `characters/`, `world/`, or `story/`
- After promoting a draft to a versioned bible file
- Do **not** re-ingest after adding drafts — `ingest.py` excludes `drafts/` automatically

**Enhanced Query Examples (What Works Right Now):**

**Story Bible Queries:**
- "What is Nerina's pilot style?" → retrieves relevant sections with citations
- "How does Tomas corrode Nerina's empathy?" → retrieves Phantom Drag/static corrosion mechanics
- "What is Fred's mask motif origin?" → cites Fred bible + Flashback bible anchor points  
- "Who created the Choir system?" → searches with design/development synonyms

**Hybrid Search (Story Bible + Web Research):**
- "Compare Nerina to Wing Zero" → searches story bible + web, combines sources
- "Evangelion compared to Black Horizon themes" → story context + external anime analysis
- "Mech anime inspiration for Choir refactor" → internal lore + genre conventions
- "What anime influenced Black Horizon?" → thematic analysis with external research

**Content Generation (AI Expansions):**
- "Expand Nerina's childhood training" → generates new content, saves to `NERINA_DRAFT_timestamp.md`
- "Add details to Nerina's combat techniques" → generates content, saves as character-specific draft
- "Suggest missing elements in Fred's arc" → AI creates new story bible entries in character-specific draft
- "Develop the static corrosion mechanics" → expands technical worldbuilding, saves as `GENERAL_DRAFT_timestamp.md`
- "Create more supporting character details" → generates content for SUPPORTING character draft

**Meta-Conversation (Thematic Analysis):**
- "What themes does Black Horizon explore?" → thematic analysis using story bible content
- "How is this similar to Evangelion?" → combines internal lore with external comparisons
- "What influences can you see in the worldbuilding?" → identifies patterns and inspirations
- "What makes this feel like a mech anime?" → style and genre analysis

## Recent Development History

**Latest Updates (December 2024):**
- Enhanced query logic with synonym expansion for better search coverage
- Improved prompting system for more natural collaboration
- Character layer refinements and personality tuning
- Version updates to v1.10.1 across all story bible files

**Canon-Guarded Personality Layer**
- Conversational, knowledgeable creative partner tone (not forced hip-hop/Star Wars)
- Natural language without gimmicks while maintaining enthusiasm
- Enhanced citation system: `**[filename | section]:**` with bold formatting
- Canon integrity with clear source grounding

**Professional Voice & Style**
- Refined system prompts for natural collaboration
- Professional citation formatting with bold headers
- Context-aware response generation

**Smart Content Management**
- Character-aware draft naming (NERINA_DRAFT, TOMAS_DRAFT, etc.)
- Automatic character detection from queries and search results
- Relevance filtering to keep conversations on-topic
- Meta-conversation support for thematic discussions

**Code Architecture Improvements**
- DRY principles applied throughout codebase
- Helper functions for common operations
- Constants for trigger lists and system prompts
- Centralized OpenAI API call handling

**Enhanced Query Intelligence**
- Content generation triggers: "expand", "add", "develop", "create", "suggest"
- Web search triggers: "vs", "compared to", anime/mech references, "similar to"
- Meta-conversation triggers: "like", "theme", "influenced by", "reminds"
- Query expansion with synonyms: "created/designed", "made/developed", "built/developed"
- Context-aware response routing for optimal information delivery
- Character detection from query content and search results

## Development Approach

**Incremental Implementation Philosophy:**
- Build features incrementally in small pieces
- Explain each function before coding  
- User manually types code for comprehension
- Test after each addition - one function at a time, no full file dumps
- This systematic method mirrors successful Angular learning and Ford interview prep

**Current Priority**: Implementing Thread Persistence (Priority 1) followed by Two-Stage Retrieval (Priority 2) to reach 77% completion and full usability as a creative collaborator.

---

*This system evolved from a simple RAG into a full AI story collaborator that solves real creative workflow problems: maintaining story consistency while providing intelligent research support for genre-aware creative development.*
