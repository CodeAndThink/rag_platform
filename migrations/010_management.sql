ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS target_user_id text;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS detail jsonb;

-- The confirmation table now serves two actions. A confirmation is only valid for its own action.
ALTER TABLE document_delete_requests ADD COLUMN IF NOT EXISTS action text NOT NULL DEFAULT 'delete';
ALTER TABLE document_delete_requests DROP CONSTRAINT IF EXISTS document_delete_requests_action_check;
ALTER TABLE document_delete_requests ADD CONSTRAINT document_delete_requests_action_check
    CHECK (action IN ('delete', 'publish'));
