-- =============================================================================
-- Migration: why an officer closed an SOS
-- Run this in Supabase SQL Editor
-- =============================================================================
ALTER TABLE assistance_requests ADD COLUMN IF NOT EXISTS closure_reason TEXT;

COMMENT ON COLUMN assistance_requests.closure_reason IS 'Reason chosen by the officer who closed this SOS';
