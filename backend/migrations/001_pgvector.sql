-- LabGuide AI - PostgreSQL/pgvector migration (docs/02 Part 10, docs/05 Part 15)
-- Apply ONCE against the production PostgreSQL database (the app's
-- knowledge_chunks.embedding column is JSON in the SQLite dev deployment).
-- After applying, the retrieval service's dense branch uses pgvector cosine
-- search; the fused RRF contract and citations are unchanged.

CREATE EXTENSION IF NOT EXISTS vector;

-- Fresh-install shape for the search table on PostgreSQL:
CREATE TABLE IF NOT EXISTS knowledge_chunks_pg (
    id             UUID PRIMARY KEY,
    source_type    TEXT NOT NULL,
    source_id      UUID NOT NULL,
    source_code    TEXT DEFAULT '',
    content_version INT DEFAULT 1,
    language       TEXT DEFAULT 'en',
    text           TEXT NOT NULL,
    embedding      vector(1536),
    search_vector  TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS knowledge_chunks_embedding_hnsw
    ON knowledge_chunks_pg USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS knowledge_chunks_fts_gin
    ON knowledge_chunks_pg USING gin (search_vector);

CREATE INDEX IF NOT EXISTS knowledge_chunks_source_idx
    ON knowledge_chunks_pg (source_type, source_id);
