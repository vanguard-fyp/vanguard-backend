-- =============================================================================
-- Migration: 20260926_drop_emergency_contacts.sql
-- Description: Personal emergency contacts are private to the citizen and are
--   now stored on-device only (SharedPreferences in the mobile app). Remove the
--   server-side table entirely for privacy.
-- =============================================================================

DROP TABLE IF EXISTS emergency_contacts CASCADE;
