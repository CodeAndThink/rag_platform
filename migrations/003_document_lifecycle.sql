ALTER TABLE documents ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'ready';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS original_path text;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE documents ADD COLUMN IF NOT EXISTS error_message text;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ingest_ocr boolean NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ocr_language text NOT NULL DEFAULT 'vi';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ocr_engine text NOT NULL DEFAULT 'rapid';
