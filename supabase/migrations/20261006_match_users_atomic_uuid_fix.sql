-- =============================================================================
-- Migration: 20261006_match_users_atomic_uuid_fix.sql
-- Description: Replaces the TEXT-typed match_users_atomic function with a
--   UUID-safe version.  The previous draft declared v_counterpart_id as TEXT,
--   which caused the runtime error:
--     "operator does not exist: uuid <> text"
--   because user_availability.user_id is UUID in the live schema.
--
--   Fix: all internal ID variables are declared UUID.  The function signature
--   still accepts p_user_id as TEXT (as sent by the edge function JSON body)
--   and casts it to UUID once at the top.
-- =============================================================================

CREATE OR REPLACE FUNCTION match_users_atomic(
    p_user_id        TEXT,    -- caller's auth UID (UUID string from edge function)
    p_role           TEXT,    -- 'requester' | 'helper'
    p_requester_uid  BIGINT,  -- pre-generated Agora UID for requester side
    p_helper_uid     BIGINT,  -- pre-generated Agora UID for helper side
    p_room_id        TEXT     -- pre-generated Agora channel name
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_caller_uuid       UUID;   -- p_user_id cast once to UUID
    v_counterpart_role  TEXT;
    v_counterpart_id    UUID;   -- UUID matches user_availability.user_id
    v_requester_id      UUID;
    v_helper_id         UUID;
    v_room              JSONB;
BEGIN
    -- Cast the caller's text ID to UUID up-front; raises an error immediately
    -- if the value is malformed rather than silently mis-comparing later.
    v_caller_uuid      := p_user_id::UUID;
    v_counterpart_role := CASE WHEN p_role = 'requester' THEN 'helper' ELSE 'requester' END;

    -- Lock the best available counterpart row so no concurrent call can
    -- claim the same person. SKIP LOCKED returns immediately (NULL) if
    -- another transaction already holds the lock on that row.
    SELECT user_id INTO v_counterpart_id
    FROM user_availability
    WHERE role         = v_counterpart_role
      AND is_available = TRUE
      AND user_id     <> v_caller_uuid          -- UUID <> UUID  ✓
    ORDER BY last_active DESC
    LIMIT 1
    FOR UPDATE SKIP LOCKED;

    IF v_counterpart_id IS NULL THEN
        RETURN jsonb_build_object('matched', FALSE);
    END IF;

    IF p_role = 'requester' THEN
        v_requester_id := v_caller_uuid;
        v_helper_id    := v_counterpart_id;
    ELSE
        v_requester_id := v_counterpart_id;
        v_helper_id    := v_caller_uuid;
    END IF;

    -- Insert the room while still holding the row-level lock.
    INSERT INTO voice_rooms (
        room_id,
        requester_id,
        helper_id,
        requester_agora_uid,
        helper_agora_uid,
        status,
        is_ai,
        created_at
    ) VALUES (
        p_room_id,
        v_requester_id,   -- UUID  ✓
        v_helper_id,      -- UUID  ✓
        p_requester_uid,
        p_helper_uid,
        'active',
        FALSE,
        NOW()
    )
    RETURNING to_jsonb(voice_rooms.*) INTO v_room;

    -- Atomically remove both participants from the available pool.
    UPDATE user_availability
    SET is_available = FALSE
    WHERE user_id IN (v_requester_id, v_helper_id);  -- UUID IN (UUID, UUID)  ✓

    RETURN jsonb_build_object(
        'matched',      TRUE,
        'room',         v_room,
        -- Return as TEXT so the edge function can include them in JSON
        -- without needing to know the UUID type.
        'requester_id', v_requester_id::TEXT,
        'helper_id',    v_helper_id::TEXT
    );
END;
$$;

GRANT EXECUTE ON FUNCTION match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT)
    TO service_role, authenticated, anon;
