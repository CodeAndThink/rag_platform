-- Approved views live in this schema, apart from the tables of the application.
-- Structured queries run as this role. It cannot log in and only reads what is granted to it.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_structured_reader') THEN
        CREATE ROLE rag_structured_reader NOLOGIN;
    END IF;
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
END $$;
GRANT rag_structured_reader TO CURRENT_USER;
CREATE SCHEMA IF NOT EXISTS analytics;
GRANT USAGE ON SCHEMA analytics TO rag_structured_reader;
