-- =============================================================================
-- Migration: 20261014_resource_request_approved_at
--
-- Records when a resource request was approved, so the request timeline shows
-- a real time for every step (requested_at, approved_at, dispatched_at,
-- delivered_at). Existing approved rows are left NULL: their approval time was
-- never recorded and is not guessed. Idempotent. Run AFTER 20261013.
-- =============================================================================

ALTER TABLE resource_requests
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ;
