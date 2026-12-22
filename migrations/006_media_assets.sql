ALTER TABLE documents ADD COLUMN IF NOT EXISTS caption_images boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS media_assets (
    id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_page integer,
    sha256 text NOT NULL,
    asset_path text NOT NULL,
    caption text NOT NULL,
    caption_model text NOT NULL,
    UNIQUE(document_id, source_page, sha256)
);
