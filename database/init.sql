-- PostgreSQL 16 + pgvector schema for the AI Tech Consultant.
-- Each task owns its own schema; tasks never read another task's tables.
-- (The zero-setup default runtime uses SQLite files under ./data with the same logical model.)
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS knowledge;   -- Task 1
CREATE SCHEMA IF NOT EXISTS inbox;       -- Task 2
CREATE SCHEMA IF NOT EXISTS scope;       -- Task 3

-- ---------------- Task 1: Knowledge Brain ----------------
CREATE TABLE IF NOT EXISTS knowledge.pages (
  url            TEXT PRIMARY KEY,
  article_id     TEXT,
  sitemap_pos    INTEGER,
  lastmod        TEXT,
  sitemap_status TEXT NOT NULL DEFAULT 'new',      -- new | updated | unchanged | removed
  crawl_status   TEXT NOT NULL DEFAULT 'pending',  -- pending | done | failed | gone
  attempts       INTEGER NOT NULL DEFAULT 0,
  last_error     TEXT,
  content_hash   TEXT,
  title          TEXT,
  active         BOOLEAN NOT NULL DEFAULT TRUE,
  first_seen     TIMESTAMPTZ DEFAULT now(),
  last_seen      TIMESTAMPTZ,
  fetched_at     TIMESTAMPTZ,
  indexed_at     TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS knowledge.articles (
  url           TEXT PRIMARY KEY REFERENCES knowledge.pages(url),
  title         TEXT,
  lastmod       TEXT,
  content_hash  TEXT,
  text          TEXT,
  sections_json JSONB,
  images_json   JSONB,
  active        BOOLEAN NOT NULL DEFAULT TRUE,
  updated_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge.image_analyses (
  image_hash    TEXT PRIMARY KEY,
  image_url     TEXT NOT NULL,
  article_url   TEXT,
  status        TEXT NOT NULL,          -- analyzed | skipped | failed
  width         INTEGER,
  height        INTEGER,
  bytes         INTEGER,
  analysis_json JSONB,
  model         TEXT,
  error         TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge.chunks (
  id              TEXT PRIMARY KEY,
  article_url     TEXT NOT NULL,
  title           TEXT,
  section         TEXT,
  source_type     TEXT NOT NULL,        -- article | screenshot | expert_answer
  text            TEXT NOT NULL,
  image_refs      JSONB,
  ord             INTEGER,
  active          BOOLEAN NOT NULL DEFAULT TRUE,
  embedding       vector(768),
  embedding_model TEXT,
  tsv             tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(title,'') || ' ' || coalesce(section,'') || ' ' || text)) STORED,
  created_at      TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON knowledge.chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON knowledge.chunks USING gin (tsv);

CREATE TABLE IF NOT EXISTS knowledge.ingestion_runs (
  id          SERIAL PRIMARY KEY,
  mode        TEXT,
  status      TEXT,
  started_at  TIMESTAMPTZ DEFAULT now(),
  finished_at TIMESTAMPTZ,
  stats_json  JSONB,
  error       TEXT
);

CREATE TABLE IF NOT EXISTS knowledge.escalations (
  id              SERIAL PRIMARY KEY,
  question        TEXT NOT NULL,
  source          TEXT,
  reason          TEXT,
  context_json    JSONB,
  status          TEXT NOT NULL DEFAULT 'open',
  current_version INTEGER NOT NULL DEFAULT 0,
  created_at      TIMESTAMPTZ DEFAULT now(),
  resolved_at     TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS knowledge.escalation_answers (
  id            SERIAL PRIMARY KEY,
  escalation_id INTEGER REFERENCES knowledge.escalations(id),
  version       INTEGER NOT NULL,
  answer        TEXT NOT NULL,
  expert        TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge.llm_calls (
  id            SERIAL PRIMARY KEY,
  purpose       TEXT, provider TEXT, model TEXT,
  input_tokens  INTEGER, output_tokens INTEGER, latency_ms INTEGER,
  cost_usd      NUMERIC(12,6), ok BOOLEAN, error TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);

-- ---------------- Task 2: Inbox Agent ----------------
CREATE TABLE IF NOT EXISTS inbox.drafts (
  id                 SERIAL PRIMARY KEY,
  email_id           TEXT NOT NULL,
  prompt_version     TEXT NOT NULL,
  classification     JSONB,
  knowledge_json     JSONB,
  draft              TEXT,
  status             TEXT NOT NULL,     -- pending_review | approved | rejected | auto_approved | blocked
  final_reply        TEXT,
  edited             BOOLEAN,
  feedback_reason    TEXT,
  reviewer           TEXT,
  model              TEXT,
  created_at         TIMESTAMPTZ DEFAULT now(),
  decided_at         TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS inbox.autonomy (
  category              TEXT PRIMARY KEY,
  consecutive_unchanged INTEGER NOT NULL DEFAULT 0,
  total_approved        INTEGER NOT NULL DEFAULT 0,
  total_edited          INTEGER NOT NULL DEFAULT 0,
  total_rejected        INTEGER NOT NULL DEFAULT 0,
  updated_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS inbox.audit_log (
  id         SERIAL PRIMARY KEY,
  event      TEXT NOT NULL,
  category   TEXT,
  email_id   TEXT,
  detail     JSONB,
  created_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------- Task 3: Meeting to Scope ----------------
CREATE TABLE IF NOT EXISTS scope.projects (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL,
  client      TEXT,
  created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS scope.transcripts (
  id          SERIAL PRIMARY KEY,
  project_id  INTEGER REFERENCES scope.projects(id),
  meeting_key TEXT,
  title       TEXT,
  meeting_date TEXT,
  payload     JSONB NOT NULL,
  created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS scope.versions (
  id            SERIAL PRIMARY KEY,
  project_id    INTEGER REFERENCES scope.projects(id),
  version       INTEGER NOT NULL,
  kind          TEXT NOT NULL,          -- baseline | change
  transcript_id INTEGER REFERENCES scope.transcripts(id),
  status        TEXT NOT NULL,          -- draft | approved | rejected | superseded
  payload       JSONB NOT NULL,
  reviewer      TEXT,
  review_notes  TEXT,
  created_at    TIMESTAMPTZ DEFAULT now(),
  decided_at    TIMESTAMPTZ,
  UNIQUE (project_id, version)
);
