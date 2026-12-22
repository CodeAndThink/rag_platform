CREATE TABLE IF NOT EXISTS parent_chunks (
    id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page integer,
    position integer NOT NULL,
    heading text,
    content text NOT NULL
);
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS parent_id text REFERENCES parent_chunks(id) ON DELETE CASCADE;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS position integer;
CREATE INDEX IF NOT EXISTS chunks_parent_id ON chunks(parent_id);
CREATE INDEX IF NOT EXISTS documents_metadata_gin ON documents USING gin(metadata);
