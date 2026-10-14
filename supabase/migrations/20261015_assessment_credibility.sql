-- =============================================================================
-- Migration: 20261015_assessment_credibility.sql
-- Description: Adds the advisory report-credibility block to incident
--   assessments ("is this report likely real?"): verdict, 0-100 score,
--   suggestion, the signals behind it and the AI photo check result.
--   Written by app/services/intelligence/credibility.py via the pipeline.
--   Advisory only: it never changes incidents.status.
-- =============================================================================

ALTER TABLE incident_assessments
    ADD COLUMN IF NOT EXISTS credibility JSONB NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN incident_assessments.credibility IS
    'Advisory report-credibility check (verdict, score, suggestion, signals, vision). Never changes incident status.';

-- Make PostgREST pick up the new column immediately.
NOTIFY pgrst, 'reload schema';
