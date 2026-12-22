ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_format text;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS media_type text;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS size_bytes bigint;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_count integer;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS markdown_page_count integer;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS document_pages (
    document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_index integer NOT NULL,
    source_page integer,
    markdown text NOT NULL,
    PRIMARY KEY (document_id, page_index)
);
