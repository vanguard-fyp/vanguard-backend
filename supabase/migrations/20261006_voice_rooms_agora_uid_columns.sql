-- =============================================================================
-- Migration: 20261006_voice_rooms_agora_uid_columns.sql
-- Description: Add requester_agora_uid / helper_agora_uid columns that
--   match-users inserts into. The previous migration (20260926) only added
--   requester_uid / helper_uid (without the _agora_ infix) which caused the
--   edge function to fail with a "column does not exist" error.
--   Also adds a unique index on room_id so callers can query by it, and a
--   unique constraint on user_availability(user_id) so upserts are safe.
-- =============================================================================

-- voice_rooms: add the _agora_ columns the edge function actually writes ------
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS requester_agora_uid BIGINT;
ALTER TABLE voice_rooms ADD COLUMN IF NOT EXISTS helper_agora_uid    BIGINT;

-- Back-fill from the legacy columns if they already have data ----------------
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'voice_rooms' AND column_name = 'requester_uid'
    ) THEN
        UPDATE voice_rooms
        SET requester_agora_uid = requester_uid
        WHERE requester_agora_uid IS NULL AND requester_uid IS NOT NULL;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'voice_rooms' AND column_name = 'helper_uid'
    ) THEN
        UPDATE voice_rooms
        SET helper_agora_uid = helper_uid
        WHERE helper_agora_uid IS NULL AND helper_uid IS NOT NULL;
    END IF;
END $$;

-- Unique index on room_id so queries by channel name are fast & correct ------
CREATE UNIQUE INDEX IF NOT EXISTS idx_voice_rooms_room_id
    ON voice_rooms (room_id)
    WHERE room_id IS NOT NULL;

-- user_availability: ensure upsert on user_id works (PK already exists but
-- the service also writes a 'role' column — make sure it is there) -----------
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS role         VARCHAR(20);
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS is_available BOOLEAN      NOT NULL DEFAULT FALSE;
ALTER TABLE user_availability ADD COLUMN IF NOT EXISTS last_active  TIMESTAMPTZ  NOT NULL DEFAULT NOW();

-- Realtime must be enabled on voice_rooms so the mobile client receives
-- INSERT events for new matched rooms.
ALTER PUBLICATION supabase_realtime ADD TABLE voice_rooms;
