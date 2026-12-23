# 04 - Multi-Agent AI Architecture
### Part 13 - Principle: agents exist only where a distinct responsibility, permission boundary, or evaluation metric justifies one. Deterministic services (state machine, library search, versioning) are code, not agents.

## 13.1 Agent map

```mermaid
flowchart LR
  U[Student] --> ORCH[Main Orchestrator Agent]
  ORCH --> INTENT[Student Intent Agent]
  ORCH --> CONV[Conversation Agent]
  ORCH --> EQ[Equipment Retrieval]
  ORCH --> EXP[Experiment Retrieval]
  ORCH --> RAG[RAG and Knowledge Agent]
  ORCH --> EXPLAIN[Educational Explanation Agent]
  ORCH --> SAFE[Safety Validation Agent]
  ORCH --> VSEARCH[Video Library Search]
  ORCH --> VDECIDE[Video Decision Agent]
  VDECIDE --> SCRIPT[Script and Storyboard Agent]
  SCRIPT --> VGEN[Video Generation Agent]
  VGEN --> SUB[Subtitle Agent]
  SUB --> VQA[Video QA Agent]
  VQA --> VLIB[Video Library Management]
  VLIB --> DB[(PostgreSQL + pgvector)]
  EQ --> DB
  EXP --> DB
  RAG --> DB
  ADMIN[Admin / Content Validation / Consistency / Version Audit / Knowledge Update / Report Agents] --> DB
```

## 13.2 Agent specifications

Common contract: every agent call is logged (`agent_execution_logs`: agent, session, inputs-hash,
tool calls, model, tokens/cost, output-schema validity, latency, decision, safety verdict).
Agents receive only the tools listed; no agent holds DB credentials or provider keys directly -
the backend mediates.

### Orchestrator (Main)
- **Responsibility:** own conversation state machine (`02 8.1`), route, enforce workflow rules
  (confirm-before-video, safety interrupts), combine results, produce final response.
- **Inputs:** message, session state, locale. **Outputs:** next state + user-facing payload (schema).
- **Tools:** all agents below (via service calls). **Failure:** any sub-agent error -> honest fallback
  message + script/browse path; never fake a result.
- **Metrics:** task completion (selection confirmed), clarification loops/session, fallback rate.

### Educational agents
| Agent | Inputs -> Outputs | Tools (only) | Failure handling | Metrics |
|-------|-------------------|--------------|-------------------|---------|
| Student Intent Agent | message -> intent enum, language (en/ur/roman-ur), entity strings, confidence | classifier model (cheap) | low confidence -> Clarify state | intent accuracy on eval set; language accuracy |
| Equipment Retrieval | entity/query -> candidate Published records (ranked, with alias match reason) | DB queries (read-only) | none found -> alternatives from same category | resolution precision@confirm |
| Experiment Retrieval | equipment_id/intent -> linked Published experiments | DB queries (read-only) | none linked -> disclose, offer browse | link correctness |
| Educational Explanation | verified record bundle -> draft explanation (why-steps, defined terms) | LLM (strong) on supplied fields only | schema/safety fail -> regenerate once, then template-only rendering from fields | groundedness (human sample), term-definition coverage |
| RAG and Knowledge | question, filters -> cited chunks/records or "not found" | hybrid search (`02 10`) | below threshold -> Tier-3 label path | Recall@5, citation precision |
| Safety Validation | draft + source record -> pass/block + reasons (deterministic checks first, then LLM review; `02 12.3`) | rules engine + LLM review | block -> content withheld, reason queued for author | false-pass = 0 tolerated; block precision |
| Conversation | state + drafts -> natural, level-appropriate phrasing in user language | LLM | tone/language mismatch -> template fallback | student comprehension checks, CSAT-lite thumbs |

### Video agents
| Agent | Inputs -> Outputs | Tools (only) | Failure handling | Metrics |
|-------|-------------------|--------------|-------------------|---------|
| Video Library Search | exact key -> Active match / similar list / none | DB query (read-only) | DB error -> fail closed (no generation!) | exact-hit rate |
| Video Decision | search result, content completeness, budget/provider flags, student choice -> serve / offer-choice / generate / script-fallback | `VideoDecisionService` (the only generation gate) | any doubt -> script fallback | **duplicate generations = 0**; reuse rate; cost/video |
| Script and Storyboard | confirmed pair + records -> scenes per `03 5.4` (JSON) | LLM strong, DB fields only | safety/QA fail -> fix loop x2 then human queue | scene completeness; safety pass rate |
| Video Generation | approved script -> render job (Route-A internal, or verified provider adapter) | FFmpeg/Remotion worker; provider APIs only if gate passed (`03 5.5`) | job retry x2 -> script fallback, honest status | render success rate; cost/min; duration accuracy |
| Subtitle | narration+timings -> WebVTT/SRT per language | timing assembler (+transcription fallback) | missing captions -> video NOT servable | caption coverage = 100% |
| Video QA | rendered file+script -> pass/flag (duration, loudness, legibility, segment coverage, safety strings present) | ffprobe checks + LLM/content checks | fail -> regenerate or script-only | QA escape rate |
| Video Library Management | passed asset -> stored Active record (checksum-confirmed) or Outdated/Flagged transitions | object storage + DB write | save fail -> draft retained, never claimed saved | save-confirmation rate |

### Administrative agents (human-in-the-loop; none can publish alone)
| Agent | Responsibility | Guardrail |
|-------|----------------|-----------|
| Content Validation | pre-publish checks: completeness, safety fields present, broken equipment-experiment links | can block publish; cannot approve own content |
| Database Consistency | orphan links, version drift, Published record referencing unpublished safety data | report + queue only |
| Video Version Audit | DB-vs-video version reconciliation (`03 5.3`) on every publish + nightly | may mark Outdated (safe direction only) |
| Knowledge Update | propose chunk re-indexing after document approval | requires approved source doc |
| Report Generation | usage, cost, reuse, QA-score reports for admins | read-only, aggregate data |

## 13.3 Hard rules implemented outside prompts
- Library-search-before-generation: `VideoDecisionService` + DB partial unique index (`03 5.2`),
  so even a misbehaving agent cannot duplicate.
- Safety interrupt (unsafe request / injury) pre-empts all agents (`02 12.2`).
- Tool permissions are per-agent allowlists enforced by the backend; LLM output is schema-validated
  JSON for every decision (intent, retrieval choice, video decision, safety verdict).
- Every production-affecting automation (publish, safety change, code fix) requires human approval.
