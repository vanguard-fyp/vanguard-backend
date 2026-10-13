-- =============================================================================
-- Migration: 20261011_drop_ai_recommendations
--
-- Removes the ai_recommendations table. Nothing read it: the console and the
-- mobile app never called the per-team recommendation endpoints, and the
-- agents only wrote audit rows (the resource agent wrote one on every view).
--
--   * Rescue advice is persisted in incident_assessments.rescue_recommendation
--     (20261010_ai_pipeline_dispatch_media.sql).
--   * Resource advice is recomputed on request by
--     GET /resources/inventory/advisory and
--     GET /resources/requests/{id}/recommendation.
--
-- Run AFTER 20261010_ai_pipeline_dispatch_media.sql. Idempotent.
-- Deploy the matching backend first (it no longer writes to this table).
-- =============================================================================

DROP TABLE IF EXISTS ai_recommendations;
