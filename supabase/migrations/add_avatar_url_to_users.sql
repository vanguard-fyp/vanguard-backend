-- =============================================================================
-- Migration: Add avatar_url to users table
-- Run this in Supabase SQL Editor if users table already exists
-- =============================================================================
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url TEXT;

COMMENT ON COLUMN users.avatar_url IS 'Officer profile photo URL stored in Supabase avatars storage bucket';
