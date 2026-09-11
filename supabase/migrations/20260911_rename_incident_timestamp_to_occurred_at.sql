-- ============================================================
-- Migration: Rename incidents.timestamp -> incidents.occurred_at
-- Date: 2026-09-11
-- Reason: "timestamp" was ambiguous and inconsistently named.
--   occurred_at  = When the disaster physically happened / was reported (START time)
--   created_at   = When the DB record was created (system audit)
--   verified_at  = When the incident was officially verified by a commander
--   resolved_at  = When the incident was marked resolved / closed (END time)
-- ============================================================

-- Step 1: Rename the column
ALTER TABLE incidents
    RENAME COLUMN "timestamp" TO occurred_at;

-- Step 2: Drop old index (if it exists) and recreate with new name
DROP INDEX IF EXISTS idx_incidents_timestamp;
CREATE INDEX IF NOT EXISTS idx_incidents_occurred_at ON incidents(occurred_at);

-- Step 3: Add a comment to the column for documentation
COMMENT ON COLUMN incidents.occurred_at IS
    'The date/time when the disaster incident physically occurred or was first reported (START time). '
    'Renamed from "timestamp" on 2026-09-11 for consistency with verified_at, resolved_at naming convention.';
