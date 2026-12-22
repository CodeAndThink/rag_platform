CREATE TABLE IF NOT EXISTS document_delete_requests (
    id text PRIMARY KEY,
    document_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    confirmed_at timestamptz
);
