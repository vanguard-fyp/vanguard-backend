-- =============================================================================
-- Migration: 20261010_ai_pipeline_dispatch_media
--
-- Smallest set of schema changes needed for:
--   1. Canonical incident analysis pipeline  -> incident_assessments
--   2. Fact provenance on incidents          -> incidents.field_verification
--   3. Emerging-hazard predictions kept OUT of the factual incidents table
--                                            -> hazard_predictions
--   4. Per-team, per-assignment personnel + human dispatch approval
--                                            -> mission_assignments / missions columns
--   5. Atomic, capacity-checked dispatch     -> dispatch_mission() / commit_team_assignments()
--   6. Private incident media bucket         -> storage bucket 'incident_media'
--
-- Idempotent: safe to run more than once. Run AFTER refine-schema.sql.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Incident fact provenance
--    { "<field>": "reported" | "verified" | "disputed" | "unknown" }
--    Fields absent from the map are treated as "reported" (legacy rows).
-- -----------------------------------------------------------------------------
ALTER TABLE incidents
    ADD COLUMN IF NOT EXISTS field_verification JSONB NOT NULL DEFAULT '{}'::jsonb;

DO $$ BEGIN
    ALTER TABLE incidents ADD CONSTRAINT chk_incident_field_verification
        CHECK (jsonb_typeof(field_verification) = 'object');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- -----------------------------------------------------------------------------
-- 2. incident_assessments — one row per analysis run (versioned history).
--    Factual incident columns are never overwritten by the pipeline; AI output
--    lives here. incidents.ai_priority_score mirrors the latest completed run.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS incident_assessments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    version INT NOT NULL CHECK (version >= 1),
    status VARCHAR(25) NOT NULL DEFAULT 'queued' CHECK (
        status IN ('queued', 'processing', 'completed', 'partial',
                   'insufficient_evidence', 'failed', 'superseded')
    ),
    trigger VARCHAR(25) NOT NULL DEFAULT 'incident_created' CHECK (
        trigger IN ('incident_created', 'manual_reassess', 'incident_updated', 'scheduled')
    ),
    requested_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    idempotency_key TEXT,
    input_fingerprint TEXT,
    -- Deterministic outputs ---------------------------------------------------
    priority_score NUMERIC(5, 2) CHECK (priority_score IS NULL OR priority_score BETWEEN 0 AND 100),
    confidence_score INT CHECK (confidence_score IS NULL OR confidence_score BETWEEN 0 AND 100),
    estimated_affected_population INT CHECK (
        estimated_affected_population IS NULL OR estimated_affected_population >= 0
    ),
    forecast_horizon_hours INT CHECK (forecast_horizon_hours IS NULL OR forecast_horizon_hours >= 0),
    -- Structured payloads (validated by the API before write) -----------------
    scoring JSONB NOT NULL DEFAULT '{}'::jsonb,
    population JSONB NOT NULL DEFAULT '{}'::jsonb,
    forecast JSONB NOT NULL DEFAULT '{}'::jsonb,
    access_constraints JSONB NOT NULL DEFAULT '{}'::jsonb,
    impact_analysis JSONB NOT NULL DEFAULT '{}'::jsonb,
    decision_recommendation JSONB NOT NULL DEFAULT '{}'::jsonb,
    rescue_recommendation JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    assumptions JSONB NOT NULL DEFAULT '[]'::jsonb,
    uncertainty JSONB NOT NULL DEFAULT '[]'::jsonb,
    validation_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    stage_status JSONB NOT NULL DEFAULT '{}'::jsonb,
    model_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_assessment_incident_version UNIQUE (incident_id, version)
);

CREATE INDEX IF NOT EXISTS idx_assessments_incident_created
    ON incident_assessments (incident_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_assessments_status ON incident_assessments (status);
-- At most ONE queued/processing run per incident: duplicate submissions and
-- double-clicked "reassess" cannot start parallel analyses.
CREATE UNIQUE INDEX IF NOT EXISTS uq_assessment_one_active_per_incident
    ON incident_assessments (incident_id)
    WHERE status IN ('queued', 'processing');
-- Client-supplied idempotency keys are unique per incident.
CREATE UNIQUE INDEX IF NOT EXISTS uq_assessment_idempotency
    ON incident_assessments (incident_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

DROP TRIGGER IF EXISTS trg_set_updated_at ON incident_assessments;
CREATE TRIGGER trg_set_updated_at BEFORE UPDATE ON incident_assessments
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. hazard_predictions — AI-predicted emerging hazards (NOT incidents).
--    A new version row is written only when a valid assessment changes.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS hazard_predictions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_key TEXT NOT NULL,           -- stable key, e.g. gdacs:<event>:<district_code>
    version INT NOT NULL CHECK (version >= 1),
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    hazard_type TEXT,
    state VARCHAR(50),
    district VARCHAR(50),
    administrative_area_id UUID REFERENCES administrative_areas(id) ON DELETE SET NULL,
    lat NUMERIC(10, 6),
    lng NUMERIC(10, 6),
    hazard_score INT CHECK (hazard_score IS NULL OR hazard_score BETWEEN 0 AND 100),
    confidence INT CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 100),
    projected_within_hours NUMERIC(6, 1),
    exposed_population INT CHECK (exposed_population IS NULL OR exposed_population >= 0),
    signals JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    uncertainty JSONB NOT NULL DEFAULT '[]'::jsonb,
    advisory TEXT,
    advisory_source VARCHAR(20) CHECK (advisory_source IN ('llm', 'rule_fallback')),
    status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'expired', 'promoted', 'dismissed')
    ),
    promoted_incident_id UUID REFERENCES incidents(id) ON DELETE SET NULL,
    reviewed_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_prediction_key_version UNIQUE (prediction_key, version)
);
CREATE INDEX IF NOT EXISTS idx_predictions_current ON hazard_predictions (is_current, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_prediction_one_current
    ON hazard_predictions (prediction_key) WHERE is_current;

-- -----------------------------------------------------------------------------
-- 4. Mission assignment personnel + approval trail
-- -----------------------------------------------------------------------------
ALTER TABLE mission_assignments
    ADD COLUMN IF NOT EXISTS assigned_personnel INT,
    ADD COLUMN IF NOT EXISTS selection_source VARCHAR(10),
    ADD COLUMN IF NOT EXISTS approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS released_at TIMESTAMPTZ;

DO $$ BEGIN
    ALTER TABLE mission_assignments ADD CONSTRAINT chk_assignment_personnel
        CHECK (assigned_personnel IS NULL OR assigned_personnel > 0);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
    ALTER TABLE mission_assignments ADD CONSTRAINT chk_assignment_selection_source
        CHECK (selection_source IS NULL OR selection_source IN ('ai', 'officer'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

ALTER TABLE missions
    ADD COLUMN IF NOT EXISTS approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS dispatch_idempotency_key TEXT,
    ADD COLUMN IF NOT EXISTS source_assessment_id UUID REFERENCES incident_assessments(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_missions_dispatch_idempotency
    ON missions (dispatch_idempotency_key) WHERE dispatch_idempotency_key IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 5. Atomic dispatch
--
-- Capacity rule (identical to app/services/mission/capacity_service.py):
--   committed(team) = SUM(COALESCE(a.assigned_personnel, team.personnel_count))
--                     over assignments with status IN
--                     ('Assigned','Accepted','En Route','On Scene')
--                     whose mission status NOT IN ('Completed','Aborted')
--   available(team) = 0 when NOT is_active OR status = 'Off Duty'
--                     else GREATEST(0, personnel_count - committed)
-- Legacy assignments without assigned_personnel count as the WHOLE team
-- (conservative: never over-commit).
--
-- Teams are locked FOR UPDATE in id order, so concurrent dispatches touching
-- the same team serialise and the second one re-reads the committed total.
-- Any failure raises -> the whole transaction (mission + assignments + team
-- status + log) rolls back; nothing is partially committed.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION commit_team_assignments(
    p_mission_id UUID,
    p_teams JSONB,              -- [{"team_id": uuid, "personnel": int, "source": "ai"|"officer"}]
    p_approver_id UUID,
    p_approver_name TEXT,
    p_approver_role TEXT
) RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    v_mission missions%ROWTYPE;
    v_item JSONB;
    v_team rescue_teams%ROWTYPE;
    v_team_id UUID;
    v_requested INT;
    v_source TEXT;
    v_committed INT;
    v_available INT;
    v_now TIMESTAMPTZ := NOW();
    v_inserted JSONB := '[]'::jsonb;
    v_ids UUID[];
BEGIN
    IF p_approver_id IS NULL THEN
        RAISE EXCEPTION 'DISPATCH_APPROVAL_REQUIRED' USING ERRCODE = 'P0001';
    END IF;
    IF p_teams IS NULL OR jsonb_typeof(p_teams) <> 'array' OR jsonb_array_length(p_teams) = 0 THEN
        RAISE EXCEPTION 'DISPATCH_NO_TEAMS' USING ERRCODE = 'P0001';
    END IF;

    SELECT * INTO v_mission FROM missions WHERE id = p_mission_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DISPATCH_MISSION_NOT_FOUND' USING ERRCODE = 'P0002';
    END IF;
    IF v_mission.status IN ('Completed', 'Aborted') THEN
        RAISE EXCEPTION 'DISPATCH_MISSION_CLOSED' USING ERRCODE = 'P0001';
    END IF;

    -- Duplicate team ids in one request are rejected.
    SELECT array_agg((e->>'team_id')::uuid ORDER BY (e->>'team_id')::uuid)
      INTO v_ids FROM jsonb_array_elements(p_teams) e;
    IF (SELECT COUNT(DISTINCT x) FROM unnest(v_ids) x) <> array_length(v_ids, 1) THEN
        RAISE EXCEPTION 'DISPATCH_DUPLICATE_TEAM' USING ERRCODE = 'P0001';
    END IF;

    -- Lock all requested teams in a deterministic order (deadlock-safe).
    PERFORM 1 FROM rescue_teams WHERE id = ANY(v_ids) ORDER BY id FOR UPDATE;

    FOR v_item IN SELECT * FROM jsonb_array_elements(p_teams) LOOP
        v_team_id := (v_item->>'team_id')::uuid;
        v_requested := (v_item->>'personnel')::int;
        v_source := COALESCE(v_item->>'source', 'officer');

        IF v_source NOT IN ('ai', 'officer') THEN
            RAISE EXCEPTION 'DISPATCH_INVALID_SOURCE:%', v_team_id USING ERRCODE = 'P0001';
        END IF;
        IF v_requested IS NULL OR v_requested <= 0 THEN
            RAISE EXCEPTION 'DISPATCH_INVALID_PERSONNEL:%', v_team_id USING ERRCODE = 'P0001';
        END IF;

        SELECT * INTO v_team FROM rescue_teams WHERE id = v_team_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'DISPATCH_TEAM_NOT_FOUND:%', v_team_id USING ERRCODE = 'P0002';
        END IF;
        IF NOT v_team.is_active OR v_team.status = 'Off Duty' THEN
            RAISE EXCEPTION 'DISPATCH_TEAM_INELIGIBLE:%', v_team_id USING ERRCODE = 'P0001';
        END IF;
        IF EXISTS (
            SELECT 1 FROM mission_assignments
            WHERE mission_id = p_mission_id AND team_id = v_team_id
              AND status IN ('Assigned', 'Accepted', 'En Route', 'On Scene')
        ) THEN
            RAISE EXCEPTION 'DISPATCH_TEAM_ALREADY_ON_MISSION:%', v_team_id USING ERRCODE = 'P0001';
        END IF;

        SELECT COALESCE(SUM(COALESCE(a.assigned_personnel, v_team.personnel_count)), 0)
          INTO v_committed
          FROM mission_assignments a
          JOIN missions m ON m.id = a.mission_id
         WHERE a.team_id = v_team_id
           AND a.status IN ('Assigned', 'Accepted', 'En Route', 'On Scene')
           AND m.status NOT IN ('Completed', 'Aborted');

        v_available := GREATEST(0, v_team.personnel_count - v_committed);
        IF v_requested > v_available THEN
            RAISE EXCEPTION 'DISPATCH_INSUFFICIENT_CAPACITY:%:%:%', v_team_id, v_requested, v_available
                USING ERRCODE = 'P0001';
        END IF;

        -- A previously completed/withdrawn row for the same (mission, team)
        -- is re-activated rather than violating UNIQUE(mission_id, team_id).
        INSERT INTO mission_assignments (
            mission_id, team_id, status, assigned_at, assigned_personnel,
            selection_source, approved_by_user_id, approved_at, released_at
        ) VALUES (
            p_mission_id, v_team_id, 'Assigned', v_now, v_requested,
            v_source, p_approver_id, v_now, NULL
        )
        ON CONFLICT (mission_id, team_id) DO UPDATE SET
            status = 'Assigned', assigned_at = v_now, assigned_personnel = v_requested,
            selection_source = v_source, approved_by_user_id = p_approver_id,
            approved_at = v_now, released_at = NULL;

        UPDATE rescue_teams SET status = 'Deployed' WHERE id = v_team_id;

        v_inserted := v_inserted || jsonb_build_object(
            'team_id', v_team_id, 'personnel', v_requested, 'source', v_source,
            'available_before', v_available
        );
    END LOOP;

    UPDATE incidents SET status = 'Responding'
     WHERE id = v_mission.incident_id AND status IN ('Verified', 'Unverified');

    INSERT INTO incident_logs (
        incident_id, actor_user_id, actor_name_snapshot, actor_role_snapshot,
        action, detail, logged_at
    ) VALUES (
        v_mission.incident_id, p_approver_id, COALESCE(p_approver_name, 'Officer'),
        p_approver_role, 'Team Assigned',
        'Approved dispatch for mission ' || v_mission.display_id || ': ' || v_inserted::text,
        v_now
    );

    RETURN jsonb_build_object('mission_id', p_mission_id, 'assignments', v_inserted);
END;
$$;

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
        dispatch_idempotency_key, source_assessment_id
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
        v_key,
        NULLIF(p_payload->>'source_assessment_id', '')::uuid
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

-- Only the backend (service role) may call the dispatch functions.
REVOKE ALL ON FUNCTION commit_team_assignments(UUID, JSONB, UUID, TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION dispatch_mission(JSONB) FROM PUBLIC;
DO $$ BEGIN
    GRANT EXECUTE ON FUNCTION commit_team_assignments(UUID, JSONB, UUID, TEXT, TEXT) TO service_role;
    GRANT EXECUTE ON FUNCTION dispatch_mission(JSONB) TO service_role;
EXCEPTION WHEN undefined_object THEN NULL; END $$;

-- -----------------------------------------------------------------------------
-- 6. Private incident media bucket. No anon/authenticated policies are created:
--    only the backend (service role, bypasses RLS) can read/write, and clients
--    receive short-lived signed URLs from GET /incidents/{id}/media.
-- -----------------------------------------------------------------------------
DO $$ BEGIN
    INSERT INTO storage.buckets (id, name, public)
    VALUES ('incident_media', 'incident_media', false)
    ON CONFLICT (id) DO UPDATE SET public = false;
EXCEPTION WHEN undefined_table THEN NULL; END $$;

-- -----------------------------------------------------------------------------
-- 7. RLS on the new tables: no anon access (the backend uses the service role).
-- -----------------------------------------------------------------------------
--    The backend MUST be configured with SUPABASE_SERVICE_ROLE_KEY for these
--    tables and the private media bucket.
-- -----------------------------------------------------------------------------
ALTER TABLE incident_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE hazard_predictions ENABLE ROW LEVEL SECURITY;
DO $$ BEGIN
    REVOKE ALL ON incident_assessments FROM anon;
    REVOKE ALL ON hazard_predictions FROM anon;
    DROP POLICY IF EXISTS "service_role_all_incident_assessments" ON incident_assessments;
    CREATE POLICY "service_role_all_incident_assessments" ON incident_assessments
        FOR ALL TO service_role USING (true) WITH CHECK (true);
    DROP POLICY IF EXISTS "service_role_all_hazard_predictions" ON hazard_predictions;
    CREATE POLICY "service_role_all_hazard_predictions" ON hazard_predictions
        FOR ALL TO service_role USING (true) WITH CHECK (true);
EXCEPTION WHEN undefined_object THEN NULL; END $$;
