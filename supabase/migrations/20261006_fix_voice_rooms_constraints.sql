-- =============================================================================
-- Migration: 20261006_fix_voice_rooms_constraints.sql
-- Description: Fixes two issues in the voice_rooms table:
--
--   1. chk_room_participants_valid was too strict: it required helper_id IS
--      NULL for AI rooms, but createAIRoom() always supplies a helper_id (the
--      AI user from the env). The constraint is relaxed so AI rooms can have
--      an optional helper_id.
--
--   2. Ensures the chk_voice_room_ended_at constraint exists with the correct
--      definition (status 'active' → ended_at IS NULL; completed/cancelled →
--      ended_at IS NOT NULL). The original 20260926 migration didn't add this.
-- =============================================================================

-- 1. Fix participant constraint -----------------------------------------------
ALTER TABLE voice_rooms
    DROP CONSTRAINT IF EXISTS chk_room_participants_valid;

ALTER TABLE voice_rooms
    ADD CONSTRAINT chk_room_participants_valid CHECK (
        -- A room always needs a requester.
        -- Human rooms: both sides required, is_ai must be false.
        -- AI rooms: requester required, helper_id is optional (may be a named
        --   AI user or NULL for an anonymous AI session).
        requester_id IS NOT NULL
        AND (
            (is_ai = FALSE AND helper_id IS NOT NULL)
            OR
            is_ai = TRUE
        )
    );

-- 2. Ensure ended_at constraint exists ----------------------------------------
ALTER TABLE voice_rooms
    DROP CONSTRAINT IF EXISTS chk_voice_room_ended_at;

ALTER TABLE voice_rooms
    ADD CONSTRAINT chk_voice_room_ended_at CHECK (
        (status = 'active'                       AND ended_at IS NULL)
        OR
        (status IN ('completed', 'cancelled')    AND ended_at IS NOT NULL)
    );
