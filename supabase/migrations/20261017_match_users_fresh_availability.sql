-- =============================================================================
-- Migration: 20261017_match_users_fresh_availability.sql
-- Description: Only match people who are still in the queue right now.
--
--   Before: match_users_atomic picked any row with is_available = TRUE. A user
--   whose app was closed or crashed while searching stayed "available" forever,
--   so a caller could be paired with someone who never joins the room. Phones
--   also wrote last_active in local time without a timezone (8 hours ahead in
--   Malaysia), so "most recently active" ordering was wrong.
--
--   After:
--   * last_active is always stamped by the database clock (trigger), whatever
--     the phone sends.
--   * The app refreshes last_active every 15 s while searching (heartbeat).
--   * match_users_atomic only considers rows active in the last 60 seconds.
--   * Human rooms left 'active' for over 3 hours (abandoned before this fix)
--     are closed once, so they cannot be mistaken for a live call.
-- =============================================================================

-- 1) Server-side timestamp for availability rows -----------------------------
CREATE OR REPLACE FUNCTION set_user_availability_last_active()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.last_active := NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_user_availability_last_active ON user_availability;
CREATE TRIGGER trg_user_availability_last_active
    BEFORE INSERT OR UPDATE ON user_availability
    FOR EACH ROW EXECUTE FUNCTION set_user_availability_last_active();

-- 2) Matcher: only counterparts seen in the last 60 s -------------------------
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
    v_counterpart_id    UUID;
    v_caller_uuid       UUID;
    v_requester_id      UUID;
    v_helper_id         UUID;
    v_room              JSONB;
BEGIN
    v_caller_uuid      := p_user_id::UUID;
    v_counterpart_role := CASE WHEN p_role = 'requester' THEN 'helper' ELSE 'requester' END;

    SELECT user_id INTO v_counterpart_id
    FROM user_availability
    WHERE role         = v_counterpart_role
      AND is_available = TRUE
      AND user_id     <> v_caller_uuid
      AND last_active  > NOW() - INTERVAL '60 seconds'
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

    INSERT INTO voice_rooms (
        room_id, requester_id, helper_id, requester_agora_uid, helper_agora_uid,
        status, is_ai, created_at
    ) VALUES (
        p_room_id, v_requester_id, v_helper_id, p_requester_uid, p_helper_uid,
        'active', FALSE, NOW()
    )
    RETURNING to_jsonb(voice_rooms.*) INTO v_room;

    UPDATE user_availability
    SET is_available = FALSE
    WHERE user_id IN (v_requester_id, v_helper_id);

    RETURN jsonb_build_object(
        'matched',      TRUE,
        'room',         v_room,
        'requester_id', v_requester_id::TEXT,
        'helper_id',    v_helper_id::TEXT
    );
END;
$$;

GRANT EXECUTE ON FUNCTION match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT)
    TO service_role, authenticated, anon;

-- 3) One-off: close abandoned human rooms ------------------------------------
UPDATE voice_rooms
SET status = 'completed', ended_at = NOW()
WHERE status = 'active'
  AND is_ai = FALSE
  AND created_at < NOW() - INTERVAL '3 hours';
