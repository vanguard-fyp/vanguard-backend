-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase PostgreSQL Schema — DDL (Production Grade)
-- Industry Standard: Internal UUID PKs + Public Display IDs
-- Run this FIRST in the Supabase SQL Editor before seed.sql
--
-- Flood sensors and SOS relay: migrations/20261103_iot_sensor_readings.sql and
-- 20261105_sos_client_request_id.sql.
-- Consolidated through migrations/20261011_drop_ai_recommendations.sql
-- (system_settings: 20261018_system_settings.sql):
-- includes the AI pipeline / dispatch / media changes of
-- 20261010_ai_pipeline_dispatch_media.sql (incident_assessments,
-- hazard_predictions, incidents.field_verification, assignment personnel and
-- approval trail, dispatch_mission(), private 'incident_media' bucket) and the
-- removal of the unused ai_recommendations table.
-- =============================================================================
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS TRIGGER AS $$ BEGIN NEW.updated_at = NOW();
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- ============================================================
-- Table: users
-- ============================================================
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    phone_number VARCHAR(30),
    agency TEXT,
    role VARCHAR(50) NOT NULL CHECK (
        role IN (
            'NADMA Lead Officer',
            'Disaster Management Officer',
            'Citizen Reporter',
            'System / Sensor Bot'
        )
    ),
    status VARCHAR(10) NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive')),
    -- Inactive = Disabled/Deactivated, admin can change
    avatar_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: disaster_types
-- Master list of disaster/incident types used across the system
-- ============================================================
CREATE TABLE IF NOT EXISTS disaster_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(20) NOT NULL UNIQUE,
    name VARCHAR(50) NOT NULL CHECK (
        name IN (
            'Flood',
            'Landslide',
            'Flash Flood',
            'Forest Fire',
            'Severe Storm',
            'Haze',
            'Earthquake',
            'Drought',
            'Other'
        )
    ),
    description TEXT,
    CONSTRAINT uq_disaster_type_name UNIQUE (name)
);

-- ============================================================
-- Table: administrative_areas
-- Canonical Malaysian administrative districts (state + district) with
-- population and geometry, used for early-warning prediction and population
-- exposure estimates. Reference data synced from:
--   - DOSM population_district (population, population_year)
--   - PLANMalaysia Sempadan Daerah FeatureServer (centroid, geometry, codes)
-- Column names are kept English for clarity: state_code / district_code map
-- to PLANMalaysia's kod_negeri / kod_daerah respectively.
-- ============================================================
CREATE TABLE IF NOT EXISTS administrative_areas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    state VARCHAR(50) NOT NULL,
    district VARCHAR(50) NOT NULL,
    state_code VARCHAR(4),
    -- PLANMalaysia kod_negeri (e.g. '03')
    district_code VARCHAR(6),
    -- PLANMalaysia kod_daerah (e.g. '0302')
    population INT CHECK (population IS NULL OR population >= 0),
    population_year INT CHECK (
        population_year IS NULL
        OR population_year BETWEEN 1900 AND 2100
    ),
    centroid_lat NUMERIC(10, 6) CHECK (
        centroid_lat IS NULL
        OR centroid_lat BETWEEN -90 AND 90
    ),
    centroid_lng NUMERIC(10, 6) CHECK (
        centroid_lng IS NULL
        OR centroid_lng BETWEEN -180 AND 180
    ),
    -- District boundary polygon as GeoJSON (WGS84). Used for point-in-area
    -- resolution; nullable because the seed subset may carry centroid only.
    geometry JSONB,
    -- Optional bounding box [min_lng, min_lat, max_lng, max_lat] for fast
    -- pre-filtering before a full point-in-polygon test.
    bbox JSONB,
    source TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_admin_area_state_district UNIQUE (state, district),
    CONSTRAINT chk_admin_area_geometry CHECK (
        geometry IS NULL
        OR jsonb_typeof(geometry) = 'object'
    ),
    CONSTRAINT chk_admin_area_bbox CHECK (
        bbox IS NULL
        OR jsonb_typeof(bbox) = 'array'
    )
);

-- ============================================================
-- Table: incidents
-- Public display ID format: INC-YYYY-NNN (e.g. INC-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS incidents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(30) NOT NULL UNIQUE,
    title TEXT NOT NULL,
    disaster_type_id UUID NOT NULL REFERENCES disaster_types(id) ON DELETE RESTRICT,
    location TEXT NOT NULL,
    state VARCHAR(50) NOT NULL,
    -- most precise place name (e.g. Mentakab); the canonical district is
    -- administrative_area_id, resolved by the backend from lat/lng
    district VARCHAR(50) NOT NULL,
    postcode VARCHAR(10),
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
    administrative_area_id UUID REFERENCES administrative_areas(id) ON DELETE SET NULL,
    severity VARCHAR(15) CHECK (
        severity IN ('Critical', 'High', 'Medium', 'Low')
    ),
    disaster_level VARCHAR(30) CHECK (
        disaster_level IN (
            'Level 1: District',
            'Level 2: State',
            'Level 3: Federal'
        )
    ),
    -- NOTE (flagged, not changed): severity/disaster_level/ai_priority_score are all nullable
    -- now with no default — worth double-checking that's intentional (e.g. AI fills these in
    -- after intake) rather than a side effect of the reformatting pass.
    occurred_at TIMESTAMPTZ NOT NULL,
    source VARCHAR(50) NOT NULL,
    reported_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        reporter_name TEXT,
        reporter_contact TEXT,
        -- audit trail: only fallback contact when reported_by_user_id is null
        status VARCHAR(15) NOT NULL DEFAULT 'Unverified' CHECK (
            status IN (
                'Unverified',
                'Verified',
                'Responding',
                'Resolved',
                'Rejected',
                'Archived'
            )
        ),
        affected_population INT NOT NULL DEFAULT 0 CHECK (affected_population >= 0),
        casualties_count INT NOT NULL DEFAULT 0 CHECK (casualties_count >= 0),
        infrastructure_damage VARCHAR(15) NOT NULL DEFAULT 'None' CHECK (
            infrastructure_damage IN (
                'Severe',
                'Moderate',
                'Minor',
                'None'
            )
        ),
        accessibility_score INT NOT NULL DEFAULT 0 CHECK (
            accessibility_score BETWEEN 0 AND 100
        ),
        weather_condition TEXT,
        description TEXT NOT NULL,
        verified_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        verified_at TIMESTAMPTZ,
        resolved_at TIMESTAMPTZ,
        resolved_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        rejection_reason TEXT,
        ai_priority_score NUMERIC(5, 2) CHECK (
            ai_priority_score BETWEEN 0 AND 100
        ),
        outcome_notes TEXT,
        media_urls TEXT [] NOT NULL DEFAULT '{}',
        -- Provenance of officer-entered facts:
        -- { "<field>": "reported" | "verified" | "disputed" | "unknown" }.
        -- Fields absent from the map are treated as "reported" (legacy rows).
        field_verification JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT chk_incident_field_verification CHECK (
            jsonb_typeof(field_verification) = 'object'
        )
);
-- =============================================================================
-- Table: Incident impact history
-- =============================================================================
CREATE TABLE IF NOT EXISTS incident_impact_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    affected_population INT NOT NULL CHECK (affected_population >= 0),
    casualties_count INT NOT NULL CHECK (casualties_count >= 0),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: incident_assessments
-- One row per analysis run of the canonical AI pipeline (versioned history).
-- Factual incident columns are never overwritten by the pipeline; AI output
-- lives here and is the source of truth. incidents.ai_priority_score is a
-- read cache of the latest usable run, kept in step by
-- trg_assessment_priority_mirror (same transaction as the assessment write).
-- ============================================================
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
    -- Deterministic outputs
    priority_score NUMERIC(5, 2) CHECK (priority_score IS NULL OR priority_score BETWEEN 0 AND 100),
    confidence_score INT CHECK (confidence_score IS NULL OR confidence_score BETWEEN 0 AND 100),
    estimated_affected_population INT CHECK (
        estimated_affected_population IS NULL OR estimated_affected_population >= 0
    ),
    forecast_horizon_hours INT CHECK (forecast_horizon_hours IS NULL OR forecast_horizon_hours >= 0),
    -- Structured payloads (validated by the API before write)
    scoring JSONB NOT NULL DEFAULT '{}'::jsonb,
    population JSONB NOT NULL DEFAULT '{}'::jsonb,
    forecast JSONB NOT NULL DEFAULT '{}'::jsonb,
    access_constraints JSONB NOT NULL DEFAULT '{}'::jsonb,
    impact_analysis JSONB NOT NULL DEFAULT '{}'::jsonb,
    decision_recommendation JSONB NOT NULL DEFAULT '{}'::jsonb,
    rescue_recommendation JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- Advisory "is this report likely real?" check (verdict, score, suggestion,
    -- signals, AI photo check). Never changes incidents.status.
    -- Written by app/services/intelligence/credibility.py.
    credibility JSONB NOT NULL DEFAULT '{}'::jsonb,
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
-- ============================================================
-- Table: hazard_predictions
-- AI-predicted emerging hazards. Kept OUT of incidents: nothing here has been
-- reported or verified. A new version row is written only when a prediction
-- materially changes; exactly one row per prediction_key is current.
-- ============================================================
CREATE TABLE IF NOT EXISTS hazard_predictions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_key TEXT NOT NULL, -- stable key, e.g. gdacs:<event>:<district_code>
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

-- ============================================================
-- Table: system_settings
-- Runtime operational thresholds tuned in System Administration; one row per
-- overridden setting (missing row = built-in default). Backend-only.
-- ============================================================
CREATE TABLE IF NOT EXISTS system_settings (
    key VARCHAR(64) PRIMARY KEY,
    value JSONB NOT NULL,
    updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: warehouses
-- Strategic disaster relief logistics depots across Malaysia
-- ============================================================
CREATE TABLE IF NOT EXISTS warehouses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    state VARCHAR(50) NOT NULL,
    district VARCHAR(50) NOT NULL,
    postcode VARCHAR(10),
    full_address TEXT NOT NULL,
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
    contact_number VARCHAR(30) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: resource_types
-- ============================================================
CREATE TABLE IF NOT EXISTS resource_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(20) NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category VARCHAR(30) NOT NULL CHECK (
        category IN (
            'Food',
            'Medical supplies',
            'Rescue equipment',
            'Vehicles',
            'Emergency supplies',
            'Other'
        )
    ),
    unit TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_resource_type_name UNIQUE (name)
);
-- ============================================================
-- Table: warehouse_inventory
-- The stock of each resource_type at each warehouse
-- ============================================================
CREATE TABLE IF NOT EXISTS warehouse_inventory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    warehouse_id UUID NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    resource_type_id UUID NOT NULL REFERENCES resource_types(id) ON DELETE RESTRICT,
    stock_level INT NOT NULL DEFAULT 0 CHECK (stock_level >= 0),
    min_threshold INT NOT NULL DEFAULT 0 CHECK (min_threshold >= 0),
    status VARCHAR(15) GENERATED ALWAYS AS (
        CASE
            WHEN stock_level = 0 THEN 'Critical'
            WHEN stock_level <= min_threshold THEN 'Low Stock'
            ELSE 'Sufficient'
        END
    ) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_warehouse_resource UNIQUE (warehouse_id, resource_type_id)
);
-- ============================================================
-- Table: resource_requests
-- display_id is the public-facing clean ID (e.g. REQ-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS resource_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(30) NOT NULL UNIQUE,
    requested_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    incident_id UUID REFERENCES incidents(id) ON DELETE
    SET NULL,
        agency TEXT NOT NULL,
        district VARCHAR(50) NOT NULL,
        resource_type_id UUID NOT NULL REFERENCES resource_types(id) ON DELETE RESTRICT,
        warehouse_id UUID REFERENCES warehouses(id) ON DELETE
    SET NULL,
        quantity_requested INT NOT NULL CHECK (quantity_requested > 0),
        urgency VARCHAR(15) NOT NULL CHECK (urgency IN ('Critical', 'High', 'Medium', 'Low')),
        status VARCHAR(20) NOT NULL DEFAULT 'Pending Approval' CHECK (
            status IN (
                'Pending Approval',
                'Approved',
                'Rejected',
                'Dispatched',
                'Delivered',
                'Fulfilled'
            )
        ),
        justification TEXT NOT NULL,
        -- requisition = depot -> one incident (stock reserved on approval);
        -- replenishment = supplier -> depot (stock added when Delivered/received)
        request_type VARCHAR(15) NOT NULL DEFAULT 'requisition',
        supplier TEXT,
        approved_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        rejection_reason TEXT,
        requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        approved_at TIMESTAMPTZ,
        dispatched_at TIMESTAMPTZ,
        delivered_at TIMESTAMPTZ,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT chk_resource_request_type CHECK (request_type IN ('requisition', 'replenishment'))
);
-- ============================================================
-- Table: rescue_teams
-- Public display ID format: TEAM-NNN (e.g. TEAM-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS rescue_teams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(20) NOT NULL UNIQUE,
    name TEXT NOT NULL,
    agency VARCHAR(10) NOT NULL CHECK (
        agency IN ('SMART', 'BOMBA', 'APM', 'PDRM', 'ATM')
    ),
    personnel_count INT NOT NULL CHECK (personnel_count > 0),
    vehicles TEXT [] NOT NULL DEFAULT '{}',
    equipment TEXT [] NOT NULL DEFAULT '{}',
    current_location TEXT NOT NULL,
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
    status VARCHAR(15) NOT NULL CHECK (
        status IN ('Available', 'Deployed', 'En Route', 'Off Duty')
    ),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    deleted_at TIMESTAMPTZ,
    contact_number VARCHAR(30) NOT NULL,
    commander TEXT NOT NULL,
    specialization TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: missions
-- Public display ID format: MIS-YYYY-NNN (e.g. MIS-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS missions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(30) NOT NULL UNIQUE,
    title TEXT NOT NULL,
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE RESTRICT,
    priority VARCHAR(15) NOT NULL CHECK (
        priority IN ('Critical', 'High', 'Medium', 'Low')
    ),
    status VARCHAR(15) NOT NULL DEFAULT 'Pending' CHECK (
        status IN (
            'Pending',
            'In Progress',
            'Completed',
            'Aborted'
        )
    ),
    estimated_completion TIMESTAMPTZ NOT NULL,
    objective TEXT NOT NULL,
    actual_completion TIMESTAMPTZ,
    -- Recommended personnel-to-deploy count produced by the Rescue
    -- Coordination Agent (nullable; populated on recommendation). Req 3.9.
    recommended_personnel INT CHECK (
        recommended_personnel IS NULL OR recommended_personnel >= 0
    ),
    -- Who approved creating/dispatching the mission (from the JWT, never the
    -- body). Each team's own approval is on mission_assignments.
    approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    approved_at TIMESTAMPTZ,
    dispatch_idempotency_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: mission_assignments
-- Associates one or more rescue teams with a mission
-- ============================================================
CREATE TABLE IF NOT EXISTS mission_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mission_id UUID NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
    team_id UUID NOT NULL REFERENCES rescue_teams(id) ON DELETE RESTRICT,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status VARCHAR(15) NOT NULL DEFAULT 'Assigned' CHECK (
        status IN (
            'Assigned',
            'Accepted',
            'En Route',
            'On Scene',
            'Completed',
            'Withdrawn'
        )
    ),
    notes TEXT,
    -- Personnel committed by this assignment. NULL = legacy row, counted as the
    -- whole team by the capacity rule (never over-commits).
    assigned_personnel INT CHECK (assigned_personnel IS NULL OR assigned_personnel > 0),
    selection_source VARCHAR(10) CHECK (
        selection_source IS NULL OR selection_source IN ('ai', 'officer')
    ),
    -- Who approved committing THIS team, and when. Equal to the mission's
    -- approver for teams sent at dispatch; differs for reinforcements added
    -- later (POST /missions/{id}/teams) or a team re-assigned after release.
    approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    approved_at TIMESTAMPTZ,
    released_at TIMESTAMPTZ,
    UNIQUE (mission_id, team_id)
);
-- ============================================================
-- Table: announcements
-- ============================================================
CREATE TABLE IF NOT EXISTS announcements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(30) NOT NULL UNIQUE,
    title TEXT NOT NULL,
    category VARCHAR(30) NOT NULL CHECK (
        category IN (
            'Emergency Alert',
            'Evacuation Order',
            'Safety Announcement'
        )
    ),
    disaster_type_id UUID REFERENCES disaster_types(id) ON DELETE RESTRICT,
    target_type VARCHAR(20) NOT NULL DEFAULT 'District' CHECK (target_type IN ('State', 'District', 'Radius')),
    target_state VARCHAR(50),
    target_districts TEXT [] NOT NULL DEFAULT '{}',
    lat NUMERIC(10, 6),
    lng NUMERIC(10, 6),
    radius_km NUMERIC(6, 2),
    severity VARCHAR(15) NOT NULL CHECK (
        severity IN ('Critical', 'High', 'Medium', 'Low')
    ),
    content TEXT NOT NULL,
    issued_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- State targeting: target_state required, no districts/coordinates.
    -- District targeting: target_state and target_districts required.
    -- Radius targeting: lat, lng and radius required.
    CONSTRAINT chk_target CHECK (
        (
            target_type = 'State'
            AND target_state IS NOT NULL
            AND lat IS NULL
            AND lng IS NULL
            AND radius_km IS NULL
        )
        OR (
            target_type = 'District'
            AND target_state IS NOT NULL
            AND target_districts <> '{}'
            AND lat IS NULL
            AND lng IS NULL
            AND radius_km IS NULL
        )
        OR (
            target_type = 'Radius'
            AND target_state IS NULL
            AND target_districts = '{}'
            AND lat IS NOT NULL
            AND lng IS NOT NULL
            AND radius_km IS NOT NULL
            AND radius_km > 0
            AND lat BETWEEN -90 AND 90
            AND lng BETWEEN -180 AND 180
        )
    ),
    CONSTRAINT chk_expiry CHECK (
        expires_at IS NULL
        OR expires_at > issued_at
    )
);
-- ============================================================
-- Table (mobile): assistance_requests
-- Citizen-submitted emergency Rescue / Medical assistance requests.
-- Public display ID format: SOS-YYYY-NNN (e.g. SOS-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS assistance_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_id VARCHAR(30) NOT NULL UNIQUE,
    request_type VARCHAR(30) NOT NULL DEFAULT 'Rescue' CHECK (
        request_type IN (
            'Rescue',
            'Medical Assistance',
            'Other'
        )
    ),
    disaster_type_id UUID REFERENCES disaster_types(id) ON DELETE RESTRICT,
    description TEXT NOT NULL,
    location TEXT NOT NULL,
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
    people_affected INT NOT NULL DEFAULT 1 CHECK (people_affected >= 0),
    media_urls TEXT [] NOT NULL DEFAULT '{}',
    reported_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        reporter_contact VARCHAR(30),
        linked_incident_id UUID REFERENCES incidents(id) ON DELETE
    SET NULL,
        handled_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'Pending' CHECK (
            status IN (
                'Pending',
                'Acknowledged',
                'Dispatched',
                'Resolved',
                'Cancelled'
            )
        ),
        priority VARCHAR(15) CHECK (
            priority IN ('Critical', 'High', 'Medium', 'Low')
        ),
        -- The phone's ID for this SOS: however many routes deliver it (a flood
        -- sensor, the phone's own queue), officers see one request.
        client_request_id UUID,
        -- Why an officer closed this SOS without (or after) sending a team.
        closure_reason TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table (mobile): evacuation_routes
-- ============================================================
CREATE TABLE IF NOT EXISTS evacuation_routes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    incident_id UUID REFERENCES incidents(id) ON DELETE CASCADE,
    destination_name TEXT,
        origin_lat NUMERIC(10, 6),
        origin_lng NUMERIC(10, 6),
        distance_km NUMERIC(6, 2) CHECK (distance_km >= 0),
        eta_minutes INT CHECK (eta_minutes >= 0),
        safety_level VARCHAR(15) NOT NULL DEFAULT 'Safe' CHECK (safety_level IN ('Safe', 'Caution', 'Avoid')),
        recommendation TEXT,
        points JSONB NOT NULL DEFAULT '[]'::jsonb,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT chk_route_origin_coordinates CHECK (
            (
                origin_lat IS NULL
                AND origin_lng IS NULL
            )
            OR (
                origin_lat IS NOT NULL
                AND origin_lng IS NOT NULL
            )
        ),
        CONSTRAINT chk_route_origin_range CHECK (
            (
                origin_lat IS NULL
                OR origin_lat BETWEEN -90 AND 90
            )
            AND (
                origin_lng IS NULL
                OR origin_lng BETWEEN -180 AND 180
            )
        ),
        CONSTRAINT chk_route_points_array CHECK (jsonb_typeof(points) = 'array')
);
-- ============================================================
-- Table (mobile): device_tokens
-- ============================================================
CREATE TABLE IF NOT EXISTS device_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE CASCADE, -- NULL: device not signed in
    token TEXT NOT NULL UNIQUE,
    platform VARCHAR(15) NOT NULL DEFAULT 'android' CHECK (platform IN ('android', 'ios', 'web')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    -- Device area for push targeting (only with the citizen's consent).
    state VARCHAR(50),
    district VARCHAR(50),
    administrative_area_id UUID REFERENCES administrative_areas(id) ON DELETE SET NULL,
    lat NUMERIC(10, 6),
    lng NUMERIC(10, 6),
    location_updated_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: notifications
-- ============================================================
CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    related_announcement_id UUID REFERENCES announcements(id) ON DELETE
    SET NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        type VARCHAR(20) NOT NULL CHECK (
            type IN ('critical', 'high', 'warning', 'info', 'success')
        ),
        category VARCHAR(50) NOT NULL DEFAULT 'System' CHECK (
            category IN (
                'Incident',
                'Mission',
                'Resource',
                'System',
                'Advisory'
            )
        ),
        channel VARCHAR(20) NOT NULL DEFAULT 'in_app' CHECK (channel IN ('in_app', 'push')),
        delivery_status VARCHAR(20) NOT NULL DEFAULT 'sent' CHECK (delivery_status IN ('sent', 'failed', 'pending')),
        link TEXT,
        is_read BOOLEAN NOT NULL DEFAULT false,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: push_jobs
-- One row per citizen push (announcement, AI prediction, manual). The API
-- queues it; the push worker (cloud/push_worker) sends it through FCM and
-- writes the counts back. Backend-only (service role), see RLS below.
-- ============================================================
CREATE TABLE IF NOT EXISTS push_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('announcement', 'prediction', 'manual')),
    source_id TEXT,
    dedupe_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    data JSONB NOT NULL DEFAULT '{}'::jsonb,
    severity VARCHAR(10) CHECK (severity IS NULL OR severity IN ('Critical', 'High', 'Medium', 'Low')),
    is_advisory BOOLEAN NOT NULL DEFAULT FALSE,
    target JSONB NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued', 'dispatched', 'dispatch_failed', 'sending',
        'sent', 'partial', 'failed', 'no_recipients', 'expired', 'cancelled'
    )),
    dispatch_attempts INT NOT NULL DEFAULT 0,
    recipients INT,
    success_count INT,
    failure_count INT,
    invalid_tokens INT,
    last_error TEXT,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    dispatched_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Tables: iot_nodes, sensor_readings
-- Flood sensor nodes upload directly to the API over Wi-Fi. A node's seq restarts
-- at boot, so a reading is identified by (node_id, boot_id, seq) and retries never
-- duplicate it. Backend-only (service role).
-- ============================================================
CREATE TABLE IF NOT EXISTS iot_nodes (
    node_id INT PRIMARY KEY CHECK (node_id BETWEEN 0 AND 65535),
    name TEXT,
    last_seen_at TIMESTAMPTZ,
    last_level_mm INT,
    last_status SMALLINT CHECK (last_status BETWEEN 0 AND 3),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS sensor_readings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    node_id INT NOT NULL REFERENCES iot_nodes(node_id) ON DELETE CASCADE,
    boot_id BIGINT NOT NULL,
    seq BIGINT NOT NULL,
    uptime_s BIGINT NOT NULL,
    level_mm INT NOT NULL CHECK (level_mm BETWEEN 0 AND 65535),
    status SMALLINT NOT NULL CHECK (status BETWEEN 0 AND 3),  -- 0 normal, 1 warning, 2 critical, 3 sensor fault
    recorded_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    UNIQUE (node_id, boot_id, seq)
);
-- ============================================================
-- Tables (mobile, Supabase-managed): voice matching
-- ============================================================
CREATE TABLE IF NOT EXISTS user_availability (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL CHECK (role IN ('requester', 'helper')),
    is_available BOOLEAN NOT NULL DEFAULT FALSE,
    last_active TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS voice_rooms (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id TEXT NOT NULL UNIQUE,
    requester_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        helper_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        requester_agora_uid BIGINT,
        helper_agora_uid BIGINT,
        status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'cancelled')),
        is_ai BOOLEAN NOT NULL DEFAULT FALSE,
        -- AI handover notes {location, hazard_type, caller_said[], ai_advised,
        -- handed_over_at}; set only on AI rooms handed over to a human
        -- (agent/nodes/call/handover.py). The helper's call screen reads it.
        ai_context JSONB,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        ended_at TIMESTAMPTZ,
        CONSTRAINT chk_voice_room_ended_at CHECK (
            (
                status = 'active'
                AND ended_at IS NULL
            )
            OR (
                status IN ('completed', 'cancelled')
                AND ended_at IS NOT NULL
            )
        ),
        CONSTRAINT chk_room_participants_valid CHECK (
            -- A room always needs a requester.
            -- Human rooms: both sides required, is_ai must be false.
            -- AI rooms: requester required, helper_id is optional (may be
            --   a named AI user or NULL for an anonymous AI session).
            requester_id IS NOT NULL
            AND (
                is_ai = FALSE AND helper_id IS NOT NULL
                OR
                is_ai = TRUE
            )
        )
);
-- ============================================================
-- Table: incident_logs
-- ============================================================
CREATE TABLE IF NOT EXISTS incident_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    actor_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        actor_name_snapshot TEXT NOT NULL,
        actor_role_snapshot TEXT,
        actor_agency_snapshot TEXT,
        action VARCHAR(50) NOT NULL CHECK (
            action IN (
                'Incident Created',
                'Incident Updated',
                'Incident Verified',
                'Severity Changed',
                'Mission Created',
                'Team Assigned',
                'Team Status Updated',
                'Mission Status Updated',
                'Resource Requested',
                'Resource Allocated',
                'Resource Rejected',
                'Resource Dispatched',
                'Resource Delivered',
                'Incident Resolved',
                'Incident Closed'
            )
        ),
        detail TEXT,
        logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Removed: ai_recommendations
-- Nothing read it. Rescue advice is persisted in incident_assessments
-- (rescue_recommendation); resource advice is recomputed on request.
-- Dropped here so re-running this file on an existing database cleans it up.
-- ============================================================
DROP TABLE IF EXISTS ai_recommendations;
-- ============================================================
-- Indexes
-- REVISED: several of the old indexes pointed at columns that no longer
-- exist after your table changes (incidents.type → disaster_type_id,
-- rescue_teams.assigned_incident_id and missions.assigned_team_id → moved
-- to mission_assignments, resource_items → resource_types/warehouse_inventory).
-- Those would have failed outright. Rebuilt below, plus indexes for every
-- new FK your latest tables introduced (disaster_type_id, mission_assignments,
-- announcements target fields, etc).
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_incidents_severity ON incidents(severity);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);
CREATE INDEX IF NOT EXISTS idx_incidents_district ON incidents(district);
CREATE INDEX IF NOT EXISTS idx_incidents_state ON incidents(state);
CREATE INDEX IF NOT EXISTS idx_incidents_disaster_type ON incidents(disaster_type_id);
CREATE INDEX IF NOT EXISTS idx_incidents_occurred_at ON incidents(occurred_at);
CREATE INDEX IF NOT EXISTS idx_incidents_display_id ON incidents(display_id);
CREATE INDEX IF NOT EXISTS idx_incidents_reported_by ON incidents(reported_by_user_id);
CREATE INDEX IF NOT EXISTS idx_incidents_admin_area ON incidents(administrative_area_id);
CREATE INDEX IF NOT EXISTS idx_impact_snapshots_incident_time ON incident_impact_snapshots(incident_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_admin_areas_state ON administrative_areas(state);
CREATE INDEX IF NOT EXISTS idx_admin_areas_district ON administrative_areas(district);
CREATE INDEX IF NOT EXISTS idx_admin_areas_state_code ON administrative_areas(state_code);
CREATE INDEX IF NOT EXISTS idx_admin_areas_district_code ON administrative_areas(district_code);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_status ON rescue_teams(status);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_agency ON rescue_teams(agency);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_display_id ON rescue_teams(display_id);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_active ON rescue_teams(is_active);
CREATE INDEX IF NOT EXISTS idx_missions_status ON missions(status);
CREATE INDEX IF NOT EXISTS idx_missions_incident ON missions(incident_id);
CREATE INDEX IF NOT EXISTS idx_missions_priority ON missions(priority);
CREATE INDEX IF NOT EXISTS idx_missions_display_id ON missions(display_id);
CREATE INDEX IF NOT EXISTS idx_mission_assignments_mission ON mission_assignments(mission_id);
CREATE INDEX IF NOT EXISTS idx_mission_assignments_team ON mission_assignments(team_id);
CREATE INDEX IF NOT EXISTS idx_mission_assignments_status ON mission_assignments(status);
CREATE INDEX IF NOT EXISTS idx_resource_types_category ON resource_types(category);
CREATE INDEX IF NOT EXISTS idx_inventory_warehouse ON warehouse_inventory(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_inventory_resource_type ON warehouse_inventory(resource_type_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_status ON resource_requests(status);
CREATE INDEX IF NOT EXISTS idx_resource_req_urgency ON resource_requests(urgency);
CREATE INDEX IF NOT EXISTS idx_resource_req_district ON resource_requests(district);
CREATE INDEX IF NOT EXISTS idx_resource_req_incident ON resource_requests(incident_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_resource_type ON resource_requests(resource_type_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_type ON resource_requests(request_type);
CREATE INDEX IF NOT EXISTS idx_resource_req_requested_by ON resource_requests(requested_by_user_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_approved_by ON resource_requests(approved_by_user_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_warehouse ON resource_requests(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_announcements_active ON announcements(active);
CREATE INDEX IF NOT EXISTS idx_announcements_severity ON announcements(severity);
CREATE INDEX IF NOT EXISTS idx_announcements_disaster_type ON announcements(disaster_type_id);
CREATE INDEX IF NOT EXISTS idx_announcements_target_type ON announcements(target_type);
CREATE INDEX IF NOT EXISTS idx_announcements_issued_by ON announcements(issued_by_user_id);
CREATE INDEX IF NOT EXISTS idx_incident_logs_incident ON incident_logs(incident_id);
CREATE INDEX IF NOT EXISTS idx_incident_logs_logged_at ON incident_logs(logged_at DESC);
CREATE INDEX IF NOT EXISTS idx_incident_logs_actor ON incident_logs(actor_user_id);
CREATE INDEX IF NOT EXISTS idx_assessments_incident_created ON incident_assessments(incident_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_assessments_status ON incident_assessments(status);
-- At most ONE queued/processing run per incident: duplicate submissions and
-- double-clicked "reassess" cannot start parallel analyses.
CREATE UNIQUE INDEX IF NOT EXISTS uq_assessment_one_active_per_incident ON incident_assessments(incident_id)
WHERE status IN ('queued', 'processing');
-- Client-supplied idempotency keys are unique per incident.
CREATE UNIQUE INDEX IF NOT EXISTS uq_assessment_idempotency ON incident_assessments(incident_id, idempotency_key)
WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_predictions_current ON hazard_predictions(is_current, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_prediction_one_current ON hazard_predictions(prediction_key)
WHERE is_current;
CREATE UNIQUE INDEX IF NOT EXISTS uq_missions_dispatch_idempotency ON missions(dispatch_idempotency_key)
WHERE dispatch_idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_assistance_status ON assistance_requests(status);
CREATE INDEX IF NOT EXISTS idx_assistance_type ON assistance_requests(request_type);
CREATE INDEX IF NOT EXISTS idx_assistance_disaster_type ON assistance_requests(disaster_type_id);
CREATE INDEX IF NOT EXISTS idx_assistance_reporter ON assistance_requests(reported_by_user_id);
CREATE INDEX IF NOT EXISTS idx_assistance_contact ON assistance_requests(reporter_contact);
CREATE INDEX IF NOT EXISTS idx_assistance_linked_incident ON assistance_requests(linked_incident_id);
CREATE INDEX IF NOT EXISTS idx_assistance_handled_by ON assistance_requests(handled_by_user_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_assistance_client_request_id ON assistance_requests(client_request_id)
    WHERE client_request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_sensor_readings_node_time ON sensor_readings(node_id, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_evac_routes_active ON evacuation_routes(is_active);
CREATE INDEX IF NOT EXISTS idx_evac_routes_safety ON evacuation_routes(safety_level);
CREATE INDEX IF NOT EXISTS idx_evac_routes_incident ON evacuation_routes(incident_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_user ON device_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_active ON device_tokens(is_active);
CREATE INDEX IF NOT EXISTS idx_device_tokens_area ON device_tokens(state, district) WHERE is_active;
CREATE INDEX IF NOT EXISTS idx_device_tokens_point ON device_tokens(lat, lng) WHERE is_active AND lat IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_push_jobs_pending ON push_jobs(created_at)
    WHERE status IN ('queued', 'dispatched', 'dispatch_failed');
CREATE INDEX IF NOT EXISTS idx_push_jobs_kind ON push_jobs(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_notifications_related_announcement ON notifications(related_announcement_id);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_status ON voice_rooms(status);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_requester ON voice_rooms(requester_id);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_helper ON voice_rooms(helper_id);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_requester_ai_context
    ON voice_rooms (requester_id, created_at DESC)
    WHERE is_ai = TRUE AND ai_context IS NOT NULL;
-- Column comments (mirrors 20261015_assessment_credibility.sql and
-- 20261016_voice_room_ai_context.sql).
COMMENT ON COLUMN incident_assessments.credibility IS
    'Advisory report-credibility check (verdict, score, suggestion, signals, vision). Never changes incident status.';
COMMENT ON COLUMN voice_rooms.ai_context IS
    'AI handover notes {location, hazard_type, caller_said[], ai_advised, handed_over_at}; set only on AI rooms that were handed over to a human.';
-- ============================================================
-- Auto-maintain updated_at on every UPDATE
-- Only tables that actually have an updated_at column go here — adding a
-- table without one just throws when the trigger fires, so this list is
-- kept in sync with your current table set (disaster_types, mission_assignments,
-- notifications, incident_logs, user_availability,
-- voice_rooms and hazard_predictions are intentionally excluded — none of
-- them have the column).
-- ============================================================
DO $$
DECLARE t TEXT;
BEGIN FOREACH t IN ARRAY ARRAY [
        'users', 'incidents', 'administrative_areas', 'warehouses',
        'resource_types', 'warehouse_inventory', 'resource_requests',
        'rescue_teams', 'missions', 'announcements', 'assistance_requests',
        'evacuation_routes', 'device_tokens', 'incident_assessments', 'push_jobs'
    ] LOOP EXECUTE format(
    'DROP TRIGGER IF EXISTS trg_set_updated_at ON %I;',
    t
);
EXECUTE format(
    'CREATE TRIGGER trg_set_updated_at BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at();',
    t
);
END LOOP;
END $$;
-- ============================================================
-- Permissions & Row Level Security
-- service_role and authenticated get full access.
-- anon is SELECT-only.
-- Per-row access is enforced by the application layer (FastAPI)
-- using the user's role from the JWT, not by database-level
-- per-role policies — keeping RLS simple and maintainable.
-- ============================================================
GRANT USAGE ON SCHEMA public TO anon,
    authenticated,
    service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO authenticated,
    service_role;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO anon;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
GRANT ALL ON TABLES TO authenticated,
    service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
GRANT SELECT ON TABLES TO anon;
DO $$
DECLARE t TEXT;
BEGIN FOREACH t IN ARRAY ARRAY [
        'users', 'disaster_types', 'incidents', 'administrative_areas',
        'warehouses', 'resource_types', 'warehouse_inventory',
        'resource_requests', 'rescue_teams', 'missions', 'mission_assignments',
        'announcements', 'assistance_requests', 'evacuation_routes',
        'device_tokens', 'notifications', 'user_availability',
        'voice_rooms', 'incident_logs'
    ] LOOP EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', t);
-- service_role bypass
EXECUTE format(
    'DROP POLICY IF EXISTS "service_role_all_%1$s" ON %1$I;', t
);
EXECUTE format(
    'CREATE POLICY "service_role_all_%1$s" ON %1$I FOR ALL TO service_role USING (true) WITH CHECK (true);', t
);
-- authenticated users (application layer enforces role-based access)
EXECUTE format(
    'DROP POLICY IF EXISTS "auth_all_%1$s" ON %1$I;', t
);
EXECUTE format(
    'CREATE POLICY "auth_all_%1$s" ON %1$I FOR ALL TO authenticated USING (true) WITH CHECK (true);', t
);
-- anon read-only
EXECUTE format(
    'DROP POLICY IF EXISTS "anon_select_%1$s" ON %1$I;', t
);
EXECUTE format(
    'CREATE POLICY "anon_select_%1$s" ON %1$I FOR SELECT TO anon USING (true);', t
);
END LOOP;
END $$;
-- ============================================================
-- AI pipeline, system-settings and sensor tables are backend-only: service_role (which bypasses RLS) is
-- the only reader/writer. They are deliberately NOT in the loop above, and the
-- blanket GRANTs above are revoked here so anon/authenticated get nothing.
-- The backend MUST run with SUPABASE_SERVICE_ROLE_KEY.
-- ============================================================
DO $$
DECLARE t TEXT;
BEGIN FOREACH t IN ARRAY ARRAY ['incident_assessments', 'hazard_predictions', 'system_settings', 'push_jobs', 'iot_nodes', 'sensor_readings'] LOOP
EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', t);
EXECUTE format('REVOKE ALL ON %I FROM anon, authenticated;', t);
EXECUTE format('DROP POLICY IF EXISTS "service_role_all_%1$s" ON %1$I;', t);
EXECUTE format(
    'CREATE POLICY "service_role_all_%1$s" ON %1$I FOR ALL TO service_role USING (true) WITH CHECK (true);', t
);
END LOOP;
END $$;
-- Confirmed impact snapshots only: skipped while affected_population is marked
-- unknown (its 0 is a schema default, not an observation).
CREATE OR REPLACE FUNCTION record_incident_impact() RETURNS TRIGGER AS $$ BEGIN
IF COALESCE(NEW.field_verification ->> 'affected_population', '') = 'unknown' THEN
    RETURN NULL;
END IF;
INSERT INTO incident_impact_snapshots (
        incident_id,
        affected_population,
        casualties_count
    )
VALUES (
        NEW.id,
        NEW.affected_population,
        NEW.casualties_count
    );
RETURN NULL;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public;

-- Snapshot triggers. The update trigger also fires when the affected population
-- changes from unknown to reported.
DROP TRIGGER IF EXISTS trg_impact_snapshot_insert ON incidents;
CREATE TRIGGER trg_impact_snapshot_insert
AFTER
INSERT ON incidents FOR EACH ROW EXECUTE FUNCTION record_incident_impact();
DROP TRIGGER IF EXISTS trg_impact_snapshot_update ON incidents;
CREATE TRIGGER trg_impact_snapshot_update
AFTER
UPDATE OF affected_population,
    casualties_count,
    field_verification ON incidents FOR EACH ROW
    WHEN (
        OLD.affected_population IS DISTINCT FROM NEW.affected_population
        OR OLD.casualties_count IS DISTINCT FROM NEW.casualties_count
        OR (OLD.field_verification ->> 'affected_population') IS DISTINCT FROM
           (NEW.field_verification ->> 'affected_population')
    ) EXECUTE FUNCTION record_incident_impact();
-- incidents.ai_priority_score = latest usable incident_assessments run (cache).
CREATE OR REPLACE FUNCTION mirror_assessment_priority() RETURNS TRIGGER AS $$
DECLARE
    v_score NUMERIC(5, 2);
BEGIN
    -- Latest usable run for this incident (by version) decides the cached score.
    SELECT a.priority_score INTO v_score
    FROM incident_assessments a
    WHERE a.incident_id = NEW.incident_id
      AND a.status IN ('completed', 'partial', 'insufficient_evidence')
      AND a.priority_score IS NOT NULL
    ORDER BY a.version DESC
    LIMIT 1;

    IF FOUND THEN
        UPDATE incidents SET ai_priority_score = v_score
        WHERE id = NEW.incident_id AND ai_priority_score IS DISTINCT FROM v_score;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public;

DROP TRIGGER IF EXISTS trg_assessment_priority_mirror ON incident_assessments;
CREATE TRIGGER trg_assessment_priority_mirror
AFTER INSERT OR UPDATE OF status, priority_score ON incident_assessments
FOR EACH ROW
WHEN (NEW.status IN ('completed', 'partial', 'insufficient_evidence') AND NEW.priority_score IS NOT NULL)
EXECUTE FUNCTION mirror_assessment_priority();
-- ============================================================
-- Permissions: history is append-only. Clients can read it; only the
-- trigger (and service_role, for manual corrections) can write it.
-- ============================================================
ALTER TABLE incident_impact_snapshots ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_incident_impact_snapshots" ON incident_impact_snapshots;
CREATE POLICY "service_role_all_incident_impact_snapshots" ON incident_impact_snapshots FOR ALL TO service_role USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "auth_select_incident_impact_snapshots" ON incident_impact_snapshots;
CREATE POLICY "auth_select_incident_impact_snapshots" ON incident_impact_snapshots FOR
SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS "anon_select_incident_impact_snapshots" ON incident_impact_snapshots;
CREATE POLICY "anon_select_incident_impact_snapshots" ON incident_impact_snapshots FOR
SELECT TO anon USING (true);
REVOKE
INSERT,
    UPDATE,
    DELETE ON incident_impact_snapshots
FROM authenticated,
    anon;
-- ============================================================
-- One-time backfill for incidents that already exist: gives each one a
-- starting point so its graph isn't empty. No-op on a fresh database, and
-- skips any incident that already has history.
-- ============================================================
INSERT INTO incident_impact_snapshots (
        incident_id,
        affected_population,
        casualties_count,
        recorded_at
    )
SELECT i.id,
    i.affected_population,
    i.casualties_count,
    COALESCE(i.updated_at, i.created_at)
FROM incidents i
WHERE NOT EXISTS (
        SELECT 1
        FROM incident_impact_snapshots s
        WHERE s.incident_id = i.id
    );
-- ============================================================
-- Supabase Storage: Avatars & Profile Photos Bucket
-- ============================================================
INSERT INTO storage.buckets (id, name, public)
VALUES ('avatars', 'avatars', true) ON CONFLICT (id) DO NOTHING;
DROP POLICY IF EXISTS "Public Access Avatars" ON storage.objects;
CREATE POLICY "Public Access Avatars" ON storage.objects FOR
SELECT USING (bucket_id = 'avatars');
DROP POLICY IF EXISTS "Public Insert Avatars" ON storage.objects;
CREATE POLICY "Public Insert Avatars" ON storage.objects FOR
INSERT WITH CHECK (bucket_id = 'avatars');
DROP POLICY IF EXISTS "Public Update Avatars" ON storage.objects;
CREATE POLICY "Public Update Avatars" ON storage.objects FOR
UPDATE USING (bucket_id = 'avatars');
-- ============================================================
-- Supabase Storage: Citizen Report Media Bucket (mobile uploads)
-- ============================================================
INSERT INTO storage.buckets (id, name, public)
VALUES ('citizen_reports', 'citizen_reports', true) ON CONFLICT (id) DO NOTHING;
DROP POLICY IF EXISTS "Public Access citizen_reports" ON storage.objects;
CREATE POLICY "Public Access citizen_reports" ON storage.objects FOR
SELECT USING (bucket_id = 'citizen_reports');
DROP POLICY IF EXISTS "Public Insert citizen_reports" ON storage.objects;
CREATE POLICY "Public Insert citizen_reports" ON storage.objects FOR
INSERT WITH CHECK (bucket_id = 'citizen_reports');
-- ============================================================
-- Supabase Storage: Private Incident Media Bucket (console uploads)
-- Separate from citizen_reports because a bucket is either public or private
-- as a whole. No anon/authenticated policies: only the backend (service role)
-- reads/writes, and clients get 15-minute signed URLs from
-- GET /incidents/{id}/media.
-- ============================================================
INSERT INTO storage.buckets (id, name, public)
VALUES ('incident_media', 'incident_media', false) ON CONFLICT (id) DO
UPDATE
SET public = false;

-- ============================================================
-- Supabase Realtime: voice_rooms must be in the publication so
-- mobile clients receive INSERT events for new matched rooms.
-- ============================================================
-- Guarded so re-running this file does not fail when the table is already
-- a member of the publication.
DO $$ BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE voice_rooms;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
-- announcements: live lists on the web console and the citizen app.
DO $$ BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE announcements;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ============================================================
-- user_availability.last_active is stamped by the database clock,
-- whatever the phone sends (phones wrote local time without a zone).
-- ============================================================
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

-- ============================================================
-- Atomic matching function
-- Performs SELECT FOR UPDATE SKIP LOCKED + INSERT voice_rooms +
-- UPDATE user_availability in a single serialisable transaction,
-- eliminating the double-match race condition.
--
-- p_user_id is TEXT (Supabase auth.uid() is a UUID but arrives as
-- text from the edge function JSON body). It is cast to UUID at the
-- point of use so it matches the UUID primary keys in this schema.
--
-- Called by the match-users edge function via:
--   supabase.rpc('match_users_atomic', { ... })
-- ============================================================
CREATE OR REPLACE FUNCTION match_users_atomic(
    p_user_id        TEXT,       -- caller's Supabase auth UID (cast → UUID inside)
    p_role           TEXT,       -- 'requester' | 'helper'
    p_requester_uid  BIGINT,     -- pre-generated Agora UID for the requester side
    p_helper_uid     BIGINT,     -- pre-generated Agora UID for the helper side
    p_room_id        TEXT        -- pre-generated Agora channel name / room identifier
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_counterpart_role  TEXT;
    v_counterpart_id    UUID;   -- UUID to match user_availability.user_id type
    v_caller_uuid       UUID;
    v_requester_id      UUID;
    v_helper_id         UUID;
    v_room              JSONB;
BEGIN
    -- Cast caller's text ID to UUID once; fail fast if it's malformed.
    v_caller_uuid      := p_user_id::UUID;
    v_counterpart_role := CASE WHEN p_role = 'requester' THEN 'helper' ELSE 'requester' END;

    -- Lock the best available counterpart row so no concurrent call can
    -- claim the same person. SKIP LOCKED returns immediately with NULL
    -- if another transaction already holds the lock on that row.
    SELECT user_id INTO v_counterpart_id
    FROM user_availability
    WHERE role         = v_counterpart_role
      AND is_available = TRUE
      AND user_id     <> v_caller_uuid
      -- Only people still searching (the app refreshes last_active every 15 s).
      AND last_active  > NOW() - INTERVAL '60 seconds'
    ORDER BY last_active DESC
    LIMIT 1
    FOR UPDATE SKIP LOCKED;

    IF v_counterpart_id IS NULL THEN
        RETURN jsonb_build_object('matched', FALSE);
    END IF;

    -- Assign requester / helper roles based on the caller's role.
    IF p_role = 'requester' THEN
        v_requester_id := v_caller_uuid;
        v_helper_id    := v_counterpart_id;
    ELSE
        v_requester_id := v_counterpart_id;
        v_helper_id    := v_caller_uuid;
    END IF;

    -- Insert the voice_rooms row while we still hold the advisory lock.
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

    -- Atomically remove both participants from the available pool.
    UPDATE user_availability
    SET is_available = FALSE
    WHERE user_id IN (v_requester_id, v_helper_id);

    RETURN jsonb_build_object(
        'matched',      TRUE,
        'room',         v_room,
        -- Return as text so the edge function can pass them back in JSON
        -- without needing to know the internal UUID type.
        'requester_id', v_requester_id::TEXT,
        'helper_id',    v_helper_id::TEXT
    );
END;
$$;

-- Recreate with the correct signature (above) and grant execute.
GRANT EXECUTE ON FUNCTION match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT)
    TO service_role, authenticated, anon;

-- -----------------------------------------------------------------------------
-- Atomic, capacity-checked mission dispatch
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

-- Only the backend (service role) may call the dispatch functions.
REVOKE ALL ON FUNCTION commit_team_assignments(UUID, JSONB, UUID, TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION dispatch_mission(JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION commit_team_assignments(UUID, JSONB, UUID, TEXT, TEXT) TO service_role;
GRANT EXECUTE ON FUNCTION dispatch_mission(JSONB) TO service_role;


-- Guest creation goes through the API; private SOS reads use verified ownership.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'assistance_requests' AND column_name = 'reporter_user_id') THEN
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                       AND table_name = 'assistance_requests' AND column_name = 'reported_by_user_id') THEN
            ALTER TABLE public.assistance_requests RENAME COLUMN reporter_user_id TO reported_by_user_id;
        ELSE
            IF EXISTS (SELECT 1 FROM public.assistance_requests
                       WHERE reporter_user_id IS NOT NULL AND reported_by_user_id IS NOT NULL
                       AND reporter_user_id::text <> reported_by_user_id::text) THEN
                RAISE EXCEPTION 'Conflicting SOS ownership columns require review';
            END IF;
            UPDATE public.assistance_requests SET reported_by_user_id = reporter_user_id::uuid
            WHERE reported_by_user_id IS NULL AND reporter_user_id IS NOT NULL;
            ALTER TABLE public.assistance_requests DROP COLUMN reporter_user_id;
        END IF;
    END IF;
END $$;

ALTER TABLE public.assistance_requests ALTER COLUMN reported_by_user_id DROP NOT NULL;
ALTER TABLE public.assistance_requests ALTER COLUMN reporter_contact TYPE text;
ALTER TABLE public.assistance_requests ENABLE ROW LEVEL SECURITY;

DO $$ DECLARE p record;
BEGIN
    FOR p IN SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = 'assistance_requests'
    LOOP
        EXECUTE format('DROP POLICY %I ON public.assistance_requests', p.policyname);
    END LOOP;
END $$;

REVOKE ALL ON public.assistance_requests FROM anon, authenticated;
GRANT SELECT ON public.assistance_requests TO authenticated;
GRANT ALL ON public.assistance_requests TO service_role;
CREATE POLICY sos_owner_read ON public.assistance_requests FOR SELECT TO authenticated
    USING (reported_by_user_id = (SELECT auth.uid()));
CREATE POLICY sos_server_access ON public.assistance_requests FOR ALL TO service_role
    USING (true) WITH CHECK (true);

-- Application roles must not be self-assigned through public.users.
CREATE OR REPLACE FUNCTION public.protect_user_authority() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Account deletion requires the account service' USING ERRCODE = '42501';
        END IF;
        IF NEW.id IS DISTINCT FROM auth.uid() THEN
            RAISE EXCEPTION 'Cannot modify another account' USING ERRCODE = '42501';
        END IF;
        IF TG_OP = 'INSERT' THEN
            IF NEW.role <> 'Citizen Reporter' OR NEW.status <> 'Active' THEN
                RAISE EXCEPTION 'Account authority is server-managed' USING ERRCODE = '42501';
            END IF;
        ELSIF NEW.id IS DISTINCT FROM OLD.id OR NEW.role IS DISTINCT FROM OLD.role
              OR NEW.status IS DISTINCT FROM OLD.status THEN
            RAISE EXCEPTION 'Account authority is server-managed' USING ERRCODE = '42501';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS protect_user_authority ON public.users;
CREATE TRIGGER protect_user_authority BEFORE INSERT OR UPDATE OR DELETE ON public.users
    FOR EACH ROW EXECUTE FUNCTION public.protect_user_authority();

COMMIT;