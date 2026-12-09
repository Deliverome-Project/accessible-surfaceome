-- Additive migration for opt-in public visibility on L1 library reviews.
-- Existing rows default to 0 (private to the Deliverome team); new submissions
-- from /v1-review/ default to is_public=1 unless the reviewer unchecks the box.
--
-- Applied to the PRIVATE surfaceome_agents database (FEEDBACK_DB).

ALTER TABLE l1_review ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0;
ALTER TABLE l1_alt_tag ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0;
