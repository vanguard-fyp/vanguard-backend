-- =============================================================================
-- Migration: 20260925_users_phone_number.sql
-- Description: Add a contact phone number column to the users table so citizen
--   registrations (and operators) can store a reachable number in the public
--   profile row, kept in sync with Supabase Auth user metadata.
-- =============================================================================

ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_number VARCHAR(30);
