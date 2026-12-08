-- Additive migration on the PRIVATE surfaceome_agents D1 database (FEEDBACK_DB binding).
-- Enables section-anchored comments and threaded replies on hosted review & paper pages.
--
-- Apply:
--   wrangler d1 execute surfaceome_agents --remote --file=cloudflare/migrations/feedback_threads_v1_private.sql

ALTER TABLE feedback ADD COLUMN section_id TEXT;
ALTER TABLE feedback ADD COLUMN section_title TEXT;
ALTER TABLE feedback ADD COLUMN parent_id TEXT;
ALTER TABLE feedback ADD COLUMN quote_exact TEXT;
ALTER TABLE feedback ADD COLUMN quote_prefix TEXT;
ALTER TABLE feedback ADD COLUMN quote_suffix TEXT;

CREATE INDEX IF NOT EXISTS idx_feedback_parent ON feedback(parent_id);
