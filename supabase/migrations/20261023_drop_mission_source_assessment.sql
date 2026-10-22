-- =============================================================================
-- Migration: 20261023_drop_mission_source_assessment
--
-- missions.source_assessment_id was written at dispatch but never read by
-- the backend, web or mobile. dispatch_mission() is recreated first so it no
-- longer inserts into the column, then the column is dropped. Idempotent.
-- (dispatch_idempotency_key stays: it stops double dispatch on retries.)
-- =============================================================================

CREATE OR REPLACE FUNCTION dispatch_mission(p_payload JSONB) RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    v_key TEXT := NULLIF(p_payload->>'idempotency_key', '');
    v_existing UUID;
    v_mission_id UUID;
    v_incident_status TEXT;
    v_year INT := EXTRACT(YEAR FROM NOW())::int;
    v_seq INT;
    v_display TEXT;
    v_result JSONB;
BEGIN
    IF v_key IS NOT NULL THEN
        SELECT id INTO v_existing FROM missions WHERE dispatch_idempotency_key = v_key;
        IF FOUND THEN
            RETURN jsonb_build_object('mission_id', v_existing, 'replayed', TRUE);
        END IF;
    END IF;

    SELECT status INTO v_incident_status FROM incidents
     WHERE id = (p_payload->>'incident_id')::uuid FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DISPATCH_INCIDENT_NOT_FOUND' USING ERRCODE = 'P0002';
    END IF;
    IF v_incident_status IN ('Resolved', 'Rejected', 'Archived') THEN
        RAISE EXCEPTION 'DISPATCH_INCIDENT_CLOSED' USING ERRCODE = 'P0001';
    END IF;

    -- Serialise display-id allocation for the year.
    PERFORM pg_advisory_xact_lock(hashtext('missions_display_id_' || v_year));
    SELECT COALESCE(MAX(NULLIF(regexp_replace(display_id, '^MIS-\d{4}-', ''), '')::int), 0) + 1
      INTO v_seq FROM missions
     WHERE display_id ~ ('^MIS-' || v_year || '-\d+$');
    v_display := 'MIS-' || v_year || '-' || lpad(v_seq::text, 3, '0');

    INSERT INTO missions (
        display_id, title, incident_id, priority, status, estimated_completion,
        objective, recommended_personnel, approved_by_user_id, approved_at,
        dispatch_idempotency_key
    ) VALUES (
        v_display,
        p_payload->>'title',
        (p_payload->>'incident_id')::uuid,
        p_payload->>'priority',
        'Pending',
        (p_payload->>'estimated_completion')::timestamptz,
        p_payload->>'objective',
        NULLIF(p_payload->>'recommended_personnel', '')::int,
        (p_payload->>'approver_id')::uuid,
        NOW(),
        v_key
    ) RETURNING id INTO v_mission_id;

    INSERT INTO incident_logs (
        incident_id, actor_user_id, actor_name_snapshot, actor_role_snapshot,
        action, detail, logged_at
    ) VALUES (
        (p_payload->>'incident_id')::uuid, (p_payload->>'approver_id')::uuid,
        COALESCE(p_payload->>'approver_name', 'Officer'), p_payload->>'approver_role',
        'Mission Created', 'Mission ' || v_display || ' approved for dispatch', NOW()
    );

    v_result := commit_team_assignments(
        v_mission_id,
        p_payload->'teams',
        (p_payload->>'approver_id')::uuid,
        p_payload->>'approver_name',
        p_payload->>'approver_role'
    );
    RETURN v_result || jsonb_build_object('display_id', v_display, 'replayed', FALSE);
END;
$$;

REVOKE ALL ON FUNCTION dispatch_mission(JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dispatch_mission(JSONB) TO service_role;

ALTER TABLE missions DROP COLUMN IF EXISTS source_assessment_id;
