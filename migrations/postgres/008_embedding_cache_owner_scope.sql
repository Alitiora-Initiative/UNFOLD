-- Embedding vectors are private derived data and must be scoped by owner.
-- Existing cache rows predate authenticated tenant partitioning and are preserved
-- under the legacy local owner; they are never re-used by authenticated owners.
ALTER TABLE embedding_cache
    ADD COLUMN IF NOT EXISTS owner_id TEXT NOT NULL DEFAULT 'local';

ALTER TABLE embedding_cache
    DROP CONSTRAINT IF EXISTS embedding_cache_pkey;

ALTER TABLE embedding_cache
    ADD CONSTRAINT embedding_cache_pkey PRIMARY KEY (owner_id, content_hash);

CREATE INDEX IF NOT EXISTS idx_embedding_cache_owner_updated
    ON embedding_cache(owner_id, updated_at DESC);

ALTER TABLE embedding_cache ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON embedding_cache FROM anon, authenticated, PUBLIC;
