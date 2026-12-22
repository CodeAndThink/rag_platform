CREATE EXTENSION IF NOT EXISTS pg_search;
CREATE INDEX IF NOT EXISTS chunks_bm25_idx
    ON chunks USING paradedb (id, content) WITH (key_field = 'id');
