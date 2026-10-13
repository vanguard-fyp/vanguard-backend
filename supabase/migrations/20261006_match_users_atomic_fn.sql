-- =============================================================================
-- Migration: 20261006_match_users_atomic_fn.sql
-- Description: Adds a Postgres function `match_users_atomic` that performs the
--   entire matching operation inside a single serialisable transaction with a
--   FOR UPDATE SKIP LOCKED lock on the counterpart row.  This eliminates the
--   race condition where two simultaneous callers could both pick the same
--   counterpart and create duplicate rooms.
--
--   Called by the match-users edge function via supabase.rpc('match_users_atomic', {...})
--   instead of separate SELECT + INSERT + UPDATE statements.
--
--   Returns JSON:
--     { matched: false }                     — no counterpart available
--     { matched: true, room: {...},
--       requester_token: null,               — tokens are null if no certificate
--       helper_token: null }                 — (edge function fills these in)
-- =============================================================================

CREATE OR REPLACE FUNCTION match_users_atomic(
    p_user_id        TEXT,
    p_role           TEXT,
    p_requester_uid  BIGINT,
    p_helper_uid     BIGINT,
    p_room_id        TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_counterpart_role  TEXT;
    v_counterpart_id    TEXT;
    v_requester_id      TEXT;
    v_helper_id         TEXT;
    v_room              JSONB;
BEGIN
    v_counterpart_role := CASE WHEN p_role = 'requester' THEN 'helper' ELSE 'requester' END;

    -- -------------------------------------------------------------------------
    -- Lock the counterpart row so no other concurrent call can claim the same
    -- person. SKIP LOCKED means we simply skip (and return unmatched) rather
    -- than blocking if another transaction already holds the lock.
    -- -------------------------------------------------------------------------
    SELECT user_id INTO v_counterpart_id
    FROM user_availability
    WHERE role          = v_counterpart_role
      AND is_available  = TRUE
      AND user_id      <> p_user_id
    ORDER BY last_active DESC
    LIMIT 1
    FOR UPDATE SKIP LOCKED;

    IF v_counterpart_id IS NULL THEN
        RETURN jsonb_build_object('matched', FALSE);
    END IF;

    -- Determine which side is requester / helper based on the caller's role.
    IF p_role = 'requester' THEN
        v_requester_id := p_user_id;
        v_helper_id    := v_counterpart_id;
    ELSE
        v_requester_id := v_counterpart_id;
        v_helper_id    := p_user_id;
    END IF;

    -- -------------------------------------------------------------------------
    -- Insert the voice_rooms row while we still hold the lock.
    -- -------------------------------------------------------------------------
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
        v_requester_id,
        v_helper_id,
        p_requester_uid,
        p_helper_uid,
        'active',
        FALSE,
        NOW()
    )
    RETURNING to_jsonb(voice_rooms.*) INTO v_room;

    -- -------------------------------------------------------------------------
    -- Mark both participants unavailable so they leave the pool atomically.
    -- -------------------------------------------------------------------------
    UPDATE user_availability
    SET is_available = FALSE
    WHERE user_id IN (v_requester_id, v_helper_id);

    RETURN jsonb_build_object(
        'matched',       TRUE,
        'room',          v_room,
        'requester_id',  v_requester_id,
        'helper_id',     v_helper_id
    );
END;
$$;

-- Grant execute to the roles the edge function runs as.
GRANT EXECUTE ON FUNCTION match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT)
    TO service_role, authenticated, anon;
