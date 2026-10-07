-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase PostgreSQL Schema — DDL (Production Grade)
-- Industry Standard: Internal UUID PKs + Public Display IDs
-- Run this FIRST in the Supabase SQL Editor before seed.sql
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
    district VARCHAR(50) NOT NULL,
    postcode VARCHAR(10),
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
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
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
-- Table: map_pois
-- ============================================================
-- need to link map in officer view and map in mobile view to view from here
CREATE TABLE IF NOT EXISTS map_pois (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    category VARCHAR(25) NOT NULL CHECK (
        category IN (
            'Shelter',
            'Hospital',
            'School',
            'Utility',
            'Road Closure',
            'Fire Station',
            'Police Station',
            'Other'
        )
    ),
    lat NUMERIC(10, 6) NOT NULL,
    lng NUMERIC(10, 6) NOT NULL,
    status VARCHAR(20) NOT NULL CHECK (
        status IN (
            'Operational',
            'Near Capacity',
            'Full',
            'Damaged',
            'Active'
        )
    ),
    capacity_current INT,
    capacity_max INT,
    details TEXT NOT NULL,
    contact TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_capacity CHECK (
        (
            capacity_current IS NULL
            AND capacity_max IS NULL
        )
        OR (
            capacity_current IS NOT NULL
            AND capacity_max IS NOT NULL
            AND capacity_current >= 0
            AND capacity_max > 0
            AND capacity_current <= capacity_max
        )
    )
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
        approved_by_user_id UUID REFERENCES users(id) ON DELETE
    SET NULL,
        rejection_reason TEXT,
        requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
    target_state TEXT,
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
    destination_poi_id UUID REFERENCES map_pois(id) ON DELETE
    SET NULL,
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
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    platform VARCHAR(15) NOT NULL DEFAULT 'android' CHECK (platform IN ('android', 'ios', 'web')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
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
-- Tables (mobile, Supabase-managed): voice matching
-- ============================================================
CREATE TABLE IF NOT EXISTS user_availability (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL CHECK (role IN ('requester', 'helper')),
    is_available BOOLEAN NOT NULL DEFAULT FALSE,
    last_active TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS matching_queue (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL CHECK (role IN ('requester', 'helper')),
    status VARCHAR(20) NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'matched', 'cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    matched_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ,
    CONSTRAINT chk_matching_queue_timestamps CHECK (
        (
            status = 'waiting'
            AND matched_at IS NULL
            AND cancelled_at IS NULL
        )
        OR (
            status = 'matched'
            AND matched_at IS NOT NULL
            AND cancelled_at IS NULL
        )
        OR (
            status = 'cancelled'
            AND cancelled_at IS NOT NULL
        )
    )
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
                'Resource Dispatched',
                'Incident Resolved',
                'Incident Closed'
            )
        ),
        detail TEXT,
        logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- ============================================================
-- Table: ai_recommendations
-- ============================================================
CREATE TABLE IF NOT EXISTS ai_recommendations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type VARCHAR(20) NOT NULL CHECK (entity_type IN ('team', 'resource', 'incident')),
    entity_id UUID NOT NULL,
    action_text TEXT NOT NULL DEFAULT '',
    rationale TEXT NOT NULL DEFAULT '',
    confidence INT NOT NULL DEFAULT 0 CHECK (
        confidence BETWEEN 0 AND 100
    ),
    risk_level VARCHAR(15) NOT NULL DEFAULT 'Medium' CHECK (
        risk_level IN ('Low', 'Medium', 'High', 'Critical')
    ),
    stream_status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (
        stream_status IN ('pending', 'streaming', 'complete', 'error')
    ),
    model_used TEXT NOT NULL DEFAULT 'rule-based-v1',
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_recommendation_completion CHECK (
        (
            stream_status = 'complete'
            AND completed_at IS NOT NULL
        )
        OR (stream_status <> 'complete')
    )
);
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
CREATE INDEX IF NOT EXISTS idx_impact_snapshots_incident_time ON incident_impact_snapshots(incident_id, recorded_at);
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
CREATE INDEX IF NOT EXISTS idx_resource_req_requested_by ON resource_requests(requested_by_user_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_approved_by ON resource_requests(approved_by_user_id);
CREATE INDEX IF NOT EXISTS idx_resource_req_warehouse ON resource_requests(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_announcements_active ON announcements(active);
CREATE INDEX IF NOT EXISTS idx_announcements_severity ON announcements(severity);
CREATE INDEX IF NOT EXISTS idx_announcements_disaster_type ON announcements(disaster_type_id);
CREATE INDEX IF NOT EXISTS idx_announcements_target_type ON announcements(target_type);
CREATE INDEX IF NOT EXISTS idx_announcements_issued_by ON announcements(issued_by_user_id);
CREATE INDEX IF NOT EXISTS idx_map_pois_category ON map_pois(category);
CREATE INDEX IF NOT EXISTS idx_map_pois_status ON map_pois(status);
CREATE INDEX IF NOT EXISTS idx_incident_logs_incident ON incident_logs(incident_id);
CREATE INDEX IF NOT EXISTS idx_incident_logs_logged_at ON incident_logs(logged_at DESC);
CREATE INDEX IF NOT EXISTS idx_incident_logs_actor ON incident_logs(actor_user_id);
CREATE INDEX IF NOT EXISTS idx_ai_rec_entity ON ai_recommendations(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_ai_rec_active ON ai_recommendations(is_active);
CREATE INDEX IF NOT EXISTS idx_assistance_status ON assistance_requests(status);
CREATE INDEX IF NOT EXISTS idx_assistance_type ON assistance_requests(request_type);
CREATE INDEX IF NOT EXISTS idx_assistance_disaster_type ON assistance_requests(disaster_type_id);
CREATE INDEX IF NOT EXISTS idx_assistance_reporter ON assistance_requests(reported_by_user_id);
CREATE INDEX IF NOT EXISTS idx_assistance_contact ON assistance_requests(reporter_contact);
CREATE INDEX IF NOT EXISTS idx_assistance_linked_incident ON assistance_requests(linked_incident_id);
CREATE INDEX IF NOT EXISTS idx_assistance_handled_by ON assistance_requests(handled_by_user_id);
CREATE INDEX IF NOT EXISTS idx_evac_routes_active ON evacuation_routes(is_active);
CREATE INDEX IF NOT EXISTS idx_evac_routes_safety ON evacuation_routes(safety_level);
CREATE INDEX IF NOT EXISTS idx_evac_routes_incident ON evacuation_routes(incident_id);
CREATE INDEX IF NOT EXISTS idx_evac_routes_destination_poi ON evacuation_routes(destination_poi_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_user ON device_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_active ON device_tokens(is_active);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_notifications_related_announcement ON notifications(related_announcement_id);
CREATE INDEX IF NOT EXISTS idx_matching_queue_status ON matching_queue(status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_matching_queue_active_user ON matching_queue(user_id)
WHERE status = 'waiting';
CREATE INDEX IF NOT EXISTS idx_voice_rooms_status ON voice_rooms(status);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_requester ON voice_rooms(requester_id);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_helper ON voice_rooms(helper_id);
-- ============================================================
-- Auto-maintain updated_at on every UPDATE
-- Only tables that actually have an updated_at column go here — adding a
-- table without one just throws when the trigger fires, so this list is
-- kept in sync with your current table set (disaster_types, mission_assignments,
-- notifications, incident_logs, user_availability, matching_queue and
-- voice_rooms are intentionally excluded — none of them have the column).
-- ============================================================
DO $$
DECLARE t TEXT;
BEGIN FOREACH t IN ARRAY ARRAY [
        'users', 'incidents', 'map_pois', 'warehouses', 'resource_types',
        'warehouse_inventory', 'resource_requests', 'rescue_teams', 'missions',
        'announcements', 'assistance_requests', 'evacuation_routes',
        'device_tokens', 'ai_recommendations'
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
        'users', 'disaster_types', 'incidents', 'map_pois', 'warehouses',
        'resource_types', 'warehouse_inventory', 'resource_requests',
        'rescue_teams', 'missions', 'mission_assignments', 'announcements',
        'assistance_requests', 'evacuation_routes', 'device_tokens',
        'notifications', 'user_availability', 'matching_queue', 'voice_rooms',
        'incident_logs', 'ai_recommendations'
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
CREATE OR REPLACE FUNCTION record_incident_impact() RETURNS TRIGGER AS $$ BEGIN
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
DROP TRIGGER IF EXISTS trg_impact_snapshot_insert ON incidents;
CREATE TRIGGER trg_impact_snapshot_insert
AFTER
INSERT ON incidents FOR EACH ROW EXECUTE FUNCTION record_incident_impact();
DROP TRIGGER IF EXISTS trg_impact_snapshot_update ON incidents;
CREATE TRIGGER trg_impact_snapshot_update
AFTER
UPDATE OF affected_population,
    casualties_count ON incidents FOR EACH ROW
    WHEN (
        OLD.affected_population IS DISTINCT
        FROM NEW.affected_population
            OR OLD.casualties_count IS DISTINCT
        FROM NEW.casualties_count
    ) EXECUTE FUNCTION record_incident_impact();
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
-- Supabase Realtime: voice_rooms must be in the publication so
-- mobile clients receive INSERT events for new matched rooms.
-- ============================================================
ALTER PUBLICATION supabase_realtime ADD TABLE voice_rooms;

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

-- Drop the TEXT-typed overload added in an earlier draft (if it exists)
-- so there is only one canonical signature.
DROP FUNCTION IF EXISTS match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT);

-- Recreate with the correct signature (above) and grant execute.
GRANT EXECUTE ON FUNCTION match_users_atomic(TEXT, TEXT, BIGINT, BIGINT, TEXT)
    TO service_role, authenticated, anon;
