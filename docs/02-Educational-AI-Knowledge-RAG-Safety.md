# 02 — Educational AI, Knowledge/RAG & Safety Architecture
### Parts 8–10, 12 · Agents themselves are specified in `04`; video policy in `03`

---

## PART 8 — Educational AI Assistant Architecture

### 8.1 Conversation state machine (deterministic skeleton, LLM only inside states)
The Orchestrator (`04`) owns this machine; the LLM never skips states.

```mermaid
stateDiagram-v2
  [*] --> Greet
  Greet --> IntentChoice : show 5 options (browse equipment / choose experiment / equipment / experiment / general)
  IntentChoice --> ResolveEntity : NL text or chip selection
  ResolveEntity --> Clarify : 0 or >1 candidates, or missing experiment choice
  Clarify --> ResolveEntity : student picks / rephrases
  ResolveEntity --> Confirm : exactly 1 equipment (+experiment if video requested)
  Confirm --> SafetyFirst : student confirms (or asks info-only: still show safety)
  SafetyFirst --> Explain : safety card rendered from DB
  Explain --> VideoDecision : only if student asked for video/lesson
  VideoDecision --> Deliver : library hit / similar-choice / script fallback / generation job
  Deliver --> FollowUp : why / questions / other item
  FollowUp --> ResolveEntity : new item
  FollowUp --> [*]
  note right of SafetyFirst : High-risk / unsafe / injury inputs\ninterrupt ANY state → SafetyInterrupt handler
```

**Clarification rules:** max 1 question per turn; always show concrete options (name + lab +
safety level); free-text rephrase accepted; after 2 failed resolutions, offer browse-page links.
**Language rules:** detect per message (script detection for Urdu Nastaliq vs Latin; Roman Urdu =
Latin script + Urdu lexicon/morphology — classifier prompt + lexicon, *evaluated on a labelled
set before launch*). Reply in the student's language; keep equipment names/formulas verbatim;
UI strings localised via i18n keys (unknown term ⇒ English term + gloss, never silent mistranslation
of safety terms — safety terms are shown bilingually).

### 8.2 What a good answer looks like (worked example, abridged)
Student (Roman Urdu): *"centrifuge ka working principle batao, experiment ke liye video chahiye"*
1. Intent=equipment + video. Resolve → `EQ-PHY-003` (unique Published)._linked experiments listed.
2. **Safety first** (from DB): Medium level; PPE: lab coat, safety glasses; “balance tubes opposite
   each other — imbalance can damage the machine and eject fragments”; stop-and-notify rule.
3. Explanation: purpose → parts (rotor, buckets, lid…) each defined → principle (centripetal
   acceleration ω²r; formula from DB field) → why balance matters → experiment steps summary with
   *why* per step → expected observation → common mistakes.
4. Confirm experiment for the lesson → library search (`03`) → outcome.

Every factual sentence is generated **from the retrieved record fields**; the UI attaches source
chips (“Equipment EQ-PHY-003 v4 · Experiment EXP-PHY-011 v2”) the student can open.

## PART 9 — Knowledge Architecture & Source Hierarchy

```
TIER 1 (authoritative, student-visible, assistant-retrievable)
  Published Equipment + Experiments + Safety + PPE records (relational DB, versioned)
  + approved documents attached to those records (manuals/SOPs approved by staff)
TIER 2 (approved documents via retrieval)
  Staff-uploaded PDFs/SOPs, chunked + indexed, each chunk carrying record/version/source metadata
TIER 3 (general scientific knowledge)
  LLM prior knowledge — ONLY for concepts, NEVER for lab-specific procedure/specs/PPE/readings.
  Must be labelled: "General educational information, not from the lab database."
  + "Confirm important operational and safety information with your instructor or lab technician."
FORBIDDEN always: inventing specs, model numbers, readings, results, formulas not in DB,
  procedures where DB procedure is missing, PPE where DB is silent.
```

**Missing-information behaviour (hard rules, tested in `08` TC-08/09):**
equipment absent → “currently unavailable in the approved database” + nearest *real* Published
alternatives by category/alias; record exists but specs/PPE/procedure field empty → render the
field as “Not recorded in the approved database yet — ask your instructor/technician” and exclude
it from generated instructions; experiment without procedure → explain objective/apparatus only,
explicitly no steps. The Safety Validation Agent (`04`) blocks outputs that violate this.

**Publication gate:** only `status=Published` + current version rows are retrievable. Draft/review
content is invisible to students and to the assistant. Archiving a record immediately removes it
from retrieval and flags dependent videos (`03 §3`).

## PART 10 — RAG & Retrieval Strategy

**Verdict: structured retrieval first; hybrid semantic search second; no fine-tuning.**

| Need | Mechanism | Why |
|------|-----------|-----|
| Exact equipment/experiment lookup | Relational queries by ID/alias/name + filters (lab/dept/status/version) | Deterministic, auditable, zero hallucination surface |
| Natural-language entity resolution (“centrifuge wali machine”) | Alias table + keyword (FTS) + semantic candidates → **student confirms** | Aliases catch real usage; semantic only *proposes*, human confirms |
| “Why does my result differ?” / concept questions over approved docs | Hybrid retrieval over Tier-2 chunks: pgvector dense + Postgres FTS, fused with Reciprocal Rank Fusion, metadata-filtered (record, version, language, Published) | Exact terms (error codes, names) survive via FTS; paraphrases via vectors; RRF avoids score-scale merging |
| Safety/PPE/procedure facts | Structured fields only — **never vector-only retrieval** | Safety must be exact-text from the record, not nearest-chunk paraphrase |

**Relational vs indexed split:** equipment/experiments/safety/PPE/versions/videos/users → PostgreSQL
tables (source of truth). Document chunks + embeddings → `knowledge_chunks` table in the same
PostgreSQL (pgvector HNSW) for MVP — one backup/transaction boundary, joins to version metadata in
SQL; move to a dedicated vector store (e.g. Qdrant) only if the evaluation set (§10.1) shows
recall/latency failure at pilot scale. FTS `tsvector` + GIN and vector HNSW indexes coexist;
RRF implemented in SQL or service code with weights logged per query.

**Citations & confidence:** every retrieved chunk/record carries `source_id, record_id, version,
updated_at`; answers cite them; retrieval returns a logged confidence (RRF score + rank + filters);
below-threshold retrieval ⇒ Tier-3 labelling or “not in database” path — never silent Tier-1 claim.

### 10.1 Retrieval evaluation (must pass before launch)
Golden set ≥150 queries (EN/Urdu/Roman Urdu; exact, alias, paraphrase, absent-entity, safety)
with expected record IDs. Metrics: entity-resolution accuracy, Recall@5 for docs, safety-field
exactness = 100%, fabricated-claim rate = 0 on eval answers (human-checked sample). Re-run on any
embedding/model/index change. *This set is the evidence — model choice follows metrics, not hype.*

### 10.2 Model strategy (no fine-tuning)
Provider-agnostic gateway (`04` Orchestrator calls a `LLMProvider` interface):
cheap/fast model for intent/language/entity tasks; strong model for script generation and
explanation drafting; embeddings: multilingual model validated on Urdu/Roman-Urdu eval queries
(Roman Urdu coverage is the differentiator — validate, don't assume). Prompts are versioned and
stored; outputs schema-validated (structured JSON for decisions; prose only after safety check).
Public Dec-2026 pricing snapshots show wide spreads (roughly US$0.10–$10 per 1M input tokens
across tiers/providers — see References in `08`), so routing by task + caching is a cost control,
and **all prices must be re-verified at procurement**. Open-source/self-hosted models remain an
option via the same interface if data-residency/cost demands it; not required for MVP.

## PART 12 — Safety-First Architecture

### 12.1 Safety levels (from DB record, never inferred by LLM)
- **Low:** standard etiquette + basic PPE.
- **Medium:** specified PPE + careful handling + instructor awareness.
- **High:** mandatory instructor/authorized-technician supervision; restricted operation;
  emergency procedures reviewed *before* operation. Verbatim warning on every relevant surface:
  > “This equipment must only be operated under the supervision of an instructor or authorized lab technician.”

### 12.2 Mandatory rules enforced in code + prompts + tests
Safety information in every relevant explanation/video, sourced from DB fields; hazards + emergency
notes rendered; high-risk items visually flagged (icon + text, not colour alone); **never** recommend
bypassing interlocks, unauthorized modification, or unsafe shortcuts; student-described unsafe
situation/injury ⇒ immediate “stop, notify lab staff” response (state-machine interrupt, `04`);
missing safety data ⇒ disclosure + staff direction, and video generation for that record is blocked.

### 12.3 Safety Validation Agent (defence in depth)
1. **Deterministic checks (no LLM):** output must contain the record's PPE/hazard/warning strings
   where required; must not contain a blocklist of unsafe directives; procedure steps must match DB
   step IDs/order; high-risk warning present iff level=High.
2. **LLM review:** compares draft vs source record for contradictions/omissions; may *flag/block*,
   may **never invent replacement procedures**.
3. **Human gate:** High-level equipment content and any safety-record change require instructor/
   technician approval before publication (`06` workflow). Blocked content → returned to authoring
   queue with reasons; students never see unvalidated drafts.
