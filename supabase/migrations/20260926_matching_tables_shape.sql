-- =============================================================================
-- Migration: 20260926_matching_tables_shape.sql
-- Description: Align voice-matching tables with the mobile MatchingService
--   column shapes (user_availability.role/is_available/last_active,
--   voice_rooms room_id/requester_id/helper_id/uids/is_ai/agora_token).
--   Idempotent + additive where possible.
-- =============================================================================

-- user_availability -----------------------------------------------------------
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS role VARCHAR(20);
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS is_available BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS last_active TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- voice_rooms -----------------------------------------------------------------
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS room_id TEXT;
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS requester_id VARCHAR(50);
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS helper_id VARCHAR(50);
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS requester_uid INT;
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS helper_uid INT;
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS is_ai BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS agora_token TEXT;

-- Relax the status check to include 'completed'/'cancelled'.
ALTER TABLE voice_rooms DROP CONSTRAINT IF EXISTS voice_rooms_status_check;
ALTER TABLE voice_rooms ADD CONSTRAINT voice_rooms_status_check
    CHECK (status IN ('active', 'completed', 'cancelled'));

-- Backfill room_id from a legacy channel_name column if it existed.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'voice_rooms' AND column_name = 'channel_name'
    ) THEN
        UPDATE voice_rooms SET room_id = channel_name WHERE room_id IS NULL;
    END IF;
END $$;
