-- Additive migration on the PUBLIC surfaceome_public D1 database (DB binding).
-- Mirrors section anchors and parent_id for approved public comments & threaded replies.
--
-- Apply:
--   wrangler d1 execute surfaceome_public --remote --file=cloudflare/migrations/feedback_threads_v1_public.sql

ALTER TABLE feedback_public ADD COLUMN section_id TEXT;
ALTER TABLE feedback_public ADD COLUMN section_title TEXT;
ALTER TABLE feedback_public ADD COLUMN parent_id TEXT;
ALTER TABLE feedback_public ADD COLUMN quote_exact TEXT;
ALTER TABLE feedback_public ADD COLUMN quote_prefix TEXT;
ALTER TABLE feedback_public ADD COLUMN quote_suffix TEXT;

CREATE INDEX IF NOT EXISTS idx_feedback_public_parent ON feedback_public(parent_id);
