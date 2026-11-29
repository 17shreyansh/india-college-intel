-- India College Data Intelligence: registry-first, claim-level evidence graph.
-- Every published value is a claim with source, document, locator, evidence and date.

CREATE TABLE IF NOT EXISTS source (
  id            serial PRIMARY KEY,
  code          text UNIQUE NOT NULL,      -- 'nirf', 'pmvl_canara', 'nmc_seat_matrix', 'aishe_dir'
  name          text NOT NULL,
  tier          smallint NOT NULL,         -- 1 registry .. 5 third-party
  licence       text,
  homepage      text
);

-- Immutable raw evidence. Bytes live in data/raw/<sha[:2]>/<sha> (content-addressed).
CREATE TABLE IF NOT EXISTS document (
  id             bigserial PRIMARY KEY,
  source_id      int REFERENCES source(id),
  url            text NOT NULL,
  final_url      text,
  content_sha256 text NOT NULL,
  text_sha256    text,                     -- hash of normalised text, for change detection
  mime           text,
  http_status    int,
  etag           text,
  last_modified  text,
  bytes          int,
  storage_key    text NOT NULL,
  fetched_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (url, content_sha256)
);
CREATE INDEX IF NOT EXISTS document_url_idx ON document(url);

-- One row per fetch attempt (including 304 / unchanged / errors) -> freshness + health metrics.
CREATE TABLE IF NOT EXISTS fetch_log (
  id          bigserial PRIMARY KEY,
  url         text NOT NULL,
  status      int,
  outcome     text,                        -- new | changed | unchanged | not_modified | error | robots_denied
  error       text,
  document_id bigint REFERENCES document(id),
  at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS institution (
  id               bigserial PRIMARY KEY,
  canonical_name   text NOT NULL,
  norm_name        text NOT NULL,
  kind             text,                   -- university | college | standalone | unknown
  state            text,
  district         text,
  city             text,
  aishe_code       text UNIQUE,            -- canonical key when known
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS institution_state_idx ON institution(state);

-- Crosswalk: every external ID points to one institution.
CREATE TABLE IF NOT EXISTS institution_identifier (
  institution_id bigint NOT NULL REFERENCES institution(id),
  scheme         text NOT NULL,            -- aishe | nirf_ir | nmc_college | domain | ...
  value          text NOT NULL,
  match_method   text,                     -- hard_key | fuzzy_auto | review_approved | seed
  match_score    real,
  PRIMARY KEY (scheme, value)
);
CREATE INDEX IF NOT EXISTS ident_inst_idx ON institution_identifier(institution_id);

CREATE TABLE IF NOT EXISTS institution_alias (
  institution_id bigint NOT NULL REFERENCES institution(id),
  alias          text NOT NULL,
  norm_alias     text NOT NULL,
  source_id      int REFERENCES source(id),
  PRIMARY KEY (institution_id, norm_alias)
);
CREATE INDEX IF NOT EXISTS alias_norm_idx ON institution_alias(norm_alias);

CREATE TABLE IF NOT EXISTS institution_relation (
  from_id   bigint NOT NULL REFERENCES institution(id),
  rel       text NOT NULL,                 -- affiliated_to | constituent_of | campus_of | renamed_from | merged_into
  to_id     bigint NOT NULL REFERENCES institution(id),
  source_id int REFERENCES source(id),
  PRIMARY KEY (from_id, rel, to_id)
);

-- Uncertain-band matches wait here for a human.
CREATE TABLE IF NOT EXISTS match_review (
  id             bigserial PRIMARY KEY,
  scheme         text NOT NULL,
  value          text NOT NULL,
  raw_name       text,
  raw_state      text,
  candidate_id   bigint REFERENCES institution(id),
  candidate_name text,
  score          real,
  status         text NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
  UNIQUE (scheme, value, candidate_id)
);

-- THE heart of the system.
CREATE TABLE IF NOT EXISTS claim (
  id               bigserial PRIMARY KEY,
  entity_type      text NOT NULL DEFAULT 'institution',
  entity_id        bigint NOT NULL,
  attribute        text NOT NULL,          -- 'nirf.rank', 'placement.median_salary', 'intake.sanctioned'
  value_json       jsonb NOT NULL,
  raw_value        text,
  academic_year    text,                   -- validity scope, e.g. '2023-24'
  qualifiers       jsonb NOT NULL DEFAULT '{}'::jsonb,  -- program_level, category, round, quota ...
  document_id      bigint REFERENCES document(id),
  locator          jsonb,                  -- page, table index, row, col, selector
  evidence_text    text,                   -- verbatim span the value came from
  method           text NOT NULL,          -- 'html_table_v1', 'pdf_table_v1', 'bulk_xlsx_v1'
  source_id        int REFERENCES source(id),
  source_tier      smallint,
  confidence       real,
  observed_at      timestamptz NOT NULL DEFAULT now(),
  last_verified_at timestamptz NOT NULL DEFAULT now(),
  superseded_by    bigint,
  status           text NOT NULL DEFAULT 'active'   -- active | conflict | rejected | expired | superseded
);
-- Idempotency: the same fact from the same document is one claim (re-seen -> bump last_verified_at).
CREATE UNIQUE INDEX IF NOT EXISTS claim_dedupe_idx ON claim
  (entity_type, entity_id, attribute, coalesce(academic_year,''), qualifiers, source_id, md5(value_json::text));
CREATE INDEX IF NOT EXISTS claim_entity_idx ON claim(entity_type, entity_id, attribute);

-- Change events are a product: power "what changed" feeds and parser-breakage QA.
CREATE TABLE IF NOT EXISTS change_event (
  id          bigserial PRIMARY KEY,
  entity_id   bigint,
  attribute   text,
  academic_year text,
  qualifiers  jsonb,
  old_value   jsonb,
  new_value   jsonb,
  kind        text,                         -- value_changed | new_claim
  claim_id    bigint REFERENCES claim(id),
  at          timestamptz NOT NULL DEFAULT now()
);

-- Per-attribute resolution policy: precedence by source and max age.
CREATE TABLE IF NOT EXISTS attribute_policy (
  attribute_prefix text PRIMARY KEY,
  source_order     text[] NOT NULL,         -- source codes, best first
  max_age_days     int
);

-- Names that belong to several distinct institutions in one state (JNTU Kakinada/Anantapur, UAS
-- Bengaluru/Dharwad/Raichur): learned from the data; for these, a matching city is mandatory.
CREATE TABLE IF NOT EXISTS ambiguous_name (
  state     text NOT NULL,
  norm_name text NOT NULL,
  evidence  text,
  PRIMARY KEY (state, norm_name)
);
