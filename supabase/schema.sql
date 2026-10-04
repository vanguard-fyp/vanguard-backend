-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase PostgreSQL Schema — DDL (Production Grade)
-- Industry Standard: Internal UUID PKs + Public Display IDs
-- Run this FIRST in the Supabase SQL Editor before seed.sql
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============================================================
-- Table 1: users
-- ============================================================
CREATE TABLE IF NOT EXISTS users (
    id              VARCHAR(50)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name            TEXT            NOT NULL,
    email           VARCHAR(255)    NOT NULL UNIQUE,
    phone_number    VARCHAR(30),
    agency          TEXT,
    role            VARCHAR(50)     NOT NULL CHECK (role IN (
                        'NADMA Lead Officer',
                        'Disaster Management Officer',
                        'Rescue Coordinator',
                        'Resource Manager',
                        'Government Administrator',
                        'Citizen Reporter',
                        'System / Sensor Bot'
                    )),
    status          VARCHAR(10)     NOT NULL DEFAULT 'Active'
                    CHECK (status IN ('Active', 'Inactive')),
    last_active     TEXT            NOT NULL DEFAULT 'Just now',
    password_hash   TEXT,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ
);

-- ============================================================
-- Table 2: incidents
-- Public display ID format: INC-YYYY-NNN (e.g. INC-2026-001)
-- Internal UUID used for all foreign key relations
-- ============================================================
CREATE TABLE IF NOT EXISTS incidents (
    id                      VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id              VARCHAR(30)     UNIQUE,          -- Public-facing clean ID (INC-2026-001)
    title                   TEXT            NOT NULL,
    type                    VARCHAR(30)     NOT NULL CHECK (type IN (
                                'Flood', 'Landslide', 'Flash Flood', 'Forest Fire', 'Severe Storm'
                            )),
    location                TEXT            NOT NULL,
    state                   VARCHAR(50)     NOT NULL,
    district                VARCHAR(50)     NOT NULL,
    postcode                VARCHAR(10)     NOT NULL,
    lat                     NUMERIC(10, 6)  NOT NULL,
    lng                     NUMERIC(10, 6)  NOT NULL,
    severity                VARCHAR(15)     NOT NULL CHECK (severity IN ('Critical', 'High', 'Medium', 'Low')),
    disaster_level          VARCHAR(30)     NOT NULL CHECK (disaster_level IN (
                                'Level 1: District', 'Level 2: State', 'Level 3: Federal'
                            )),
    occurred_at             TIMESTAMPTZ     NOT NULL,        -- Disaster occurrence / start time (formerly timestamp)
    source                  VARCHAR(50)     NOT NULL,
    source_type             VARCHAR(30)     DEFAULT 'Agency Patrol',
    reported_by_user_id     VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    reporter_name           TEXT,
    status                  VARCHAR(15)     NOT NULL DEFAULT 'Unverified' CHECK (status IN (
                                'Unverified', 'Verified', 'Responding', 'Resolved', 'Rejected', 'Archived'
                            )),
    affected_population     INT             NOT NULL DEFAULT 0 CHECK (affected_population >= 0),
    casualties_count        INT             NOT NULL DEFAULT 0 CHECK (casualties_count >= 0),
    infrastructure_damage   VARCHAR(15)     NOT NULL DEFAULT 'None' CHECK (infrastructure_damage IN (
                                'Severe', 'Moderate', 'Minor', 'None'
                            )),
    accessibility_score     INT             NOT NULL DEFAULT 50 CHECK (accessibility_score BETWEEN 0 AND 100),
    weather_condition       TEXT            NOT NULL,
    description             TEXT            NOT NULL,
    reporter_contact        TEXT,
    verified_by             TEXT,
    verified_by_user_id     VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    verified_at             TIMESTAMPTZ,                     -- Timestamp when incident was officially verified
    resolved_at             TIMESTAMPTZ,                     -- Timestamp when incident was marked resolved / closed
    resolved_by_user_id     VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    rejection_reason        TEXT,
    ai_priority_score       NUMERIC(5, 2)   NOT NULL DEFAULT 50.0 CHECK (ai_priority_score BETWEEN 0 AND 100),
    media_urls              TEXT[]          NOT NULL DEFAULT '{}',   -- Citizen-uploaded photo/video evidence URLs
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 3: map_pois
-- ============================================================
CREATE TABLE IF NOT EXISTS map_pois (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name            TEXT            NOT NULL,
    category        VARCHAR(25)     NOT NULL CHECK (category IN (
                        'Shelter', 'Hospital', 'School', 'Utility', 'Rescue Team', 'Road Closure',
                        'Fire Station', 'Police Station', 'Other'
                    )),
    lat             NUMERIC(10, 6)  NOT NULL,
    lng             NUMERIC(10, 6)  NOT NULL,
    status          VARCHAR(20)     NOT NULL CHECK (status IN (
                        'Operational', 'Near Capacity', 'Full', 'Damaged', 'Active'
                    )),
    capacity_current INT,
    capacity_max    INT,
    details         TEXT            NOT NULL,
    contact         TEXT,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_capacity CHECK (
        (capacity_current IS NULL AND capacity_max IS NULL) OR
        (capacity_current IS NOT NULL AND capacity_max IS NOT NULL AND capacity_current >= 0 AND capacity_max > 0)
    )
);

-- ============================================================
-- Table 4: warehouses
-- Strategic disaster relief logistics depots across Malaysia
-- ============================================================
CREATE TABLE IF NOT EXISTS warehouses (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name                TEXT            NOT NULL,
    state               VARCHAR(50)     NOT NULL,
    district            VARCHAR(50)     NOT NULL,
    full_address        TEXT            NOT NULL,
    lat                 NUMERIC(10, 6)  NOT NULL,
    lng                 NUMERIC(10, 6)  NOT NULL,
    contact_number      VARCHAR(30)     NOT NULL,
    capacity_status     VARCHAR(20)     NOT NULL DEFAULT 'Operational' CHECK (capacity_status IN ('Operational', 'Near Capacity', 'Full')),
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     DEFAULT NULL
);

-- ============================================================
-- Table 5: resource_items
-- Public display ID format: RES-NNN (e.g. RES-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS resource_items (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id          VARCHAR(20)     UNIQUE,              -- Public-facing resource code (RES-001)
    name                TEXT            NOT NULL,
    category            VARCHAR(30)     NOT NULL CHECK (category IN (
                            'Food', 'Medical supplies', 'Rescue equipment', 'Vehicles', 'Emergency supplies'
                        )),
    unit                TEXT            NOT NULL,
    stock_level         INT             NOT NULL DEFAULT 0 CHECK (stock_level >= 0),
    min_threshold       INT             NOT NULL DEFAULT 0 CHECK (min_threshold >= 0),
    warehouse_id        VARCHAR(60)     NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    status              VARCHAR(15)     NOT NULL CHECK (status IN ('Sufficient', 'Low Stock', 'Critical')),
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     DEFAULT NULL
);

-- ============================================================
-- Table 6: rescue_teams
-- Public display ID format: TEAM-NNN (e.g. TEAM-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS rescue_teams (
    id                      VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id              VARCHAR(20)     UNIQUE,          -- Public-facing team code (TEAM-001)
    name                    TEXT            NOT NULL,
    agency                  VARCHAR(10)     NOT NULL CHECK (agency IN ('SMART', 'BOMBA', 'APM', 'PDRM', 'ATM')),
    personnel_count         INT             NOT NULL CHECK (personnel_count > 0),
    vehicles                TEXT[]          NOT NULL DEFAULT '{}',
    equipment               TEXT[]          NOT NULL DEFAULT '{}',
    current_location        TEXT            NOT NULL,
    lat                     NUMERIC(10, 6)  NOT NULL,
    lng                     NUMERIC(10, 6)  NOT NULL,
    status                  VARCHAR(15)     NOT NULL CHECK (status IN ('Available', 'Deployed', 'En Route', 'Off Duty', 'Deleted')),
    assigned_incident_id    VARCHAR(60)     REFERENCES incidents(id) ON DELETE SET NULL,
    contact_number          VARCHAR(30)     NOT NULL,
    commander               TEXT            NOT NULL,
    specialization          TEXT,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 7: missions
-- Public display ID format: MIS-YYYY-NNN (e.g. MIS-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS missions (
    id                      VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id              VARCHAR(30)     UNIQUE,          -- Public-facing mission code (MIS-2026-001)
    title                   TEXT            NOT NULL,
    incident_id             VARCHAR(60)     NOT NULL REFERENCES incidents(id) ON DELETE RESTRICT,
    incident_location       TEXT            NOT NULL,
    assigned_team_id        VARCHAR(60)     NOT NULL REFERENCES rescue_teams(id) ON DELETE RESTRICT,
    team_name               TEXT            NOT NULL,
    agency                  TEXT            NOT NULL,
    priority                VARCHAR(15)     NOT NULL CHECK (priority IN ('Critical', 'High', 'Medium', 'Low')),
    status                  VARCHAR(15)     NOT NULL DEFAULT 'Pending' CHECK (status IN (
                                'Pending', 'In Progress', 'Completed', 'Aborted'
                            )),
    assigned_time           TIMESTAMPTZ     NOT NULL,
    estimated_completion    TIMESTAMPTZ     NOT NULL,
    objective               TEXT            NOT NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 8: resource_requests
-- request_id is the public-facing clean ID (e.g. REQ-2026-001)
-- id (internal UUID) is used for API routing but not exposed in UI
-- ============================================================
CREATE TABLE IF NOT EXISTS resource_requests (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    request_id          VARCHAR(30)     NOT NULL UNIQUE,     -- Public clean ID (REQ-2026-001)
    request_user_id     VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    agency              TEXT            NOT NULL,
    district            VARCHAR(50)     NOT NULL,
    resource_category   VARCHAR(30)     NOT NULL,
    resource_item_id    VARCHAR(60)     REFERENCES resource_items(id) ON DELETE SET NULL,
    item_requested      TEXT            NOT NULL,
    quantity_requested  INT             NOT NULL CHECK (quantity_requested > 0),
    unit                TEXT            NOT NULL,
    urgency             VARCHAR(15)     NOT NULL CHECK (urgency IN ('Critical', 'High', 'Medium', 'Low')),
    status              VARCHAR(20)     NOT NULL DEFAULT 'Pending Approval' CHECK (status IN (
                            'Pending Approval', 'Approved', 'Rejected', 'Dispatched', 'Delivered', 'Fulfilled'
                        )),
    timestamp           TIMESTAMPTZ     NOT NULL,
    justification       TEXT            NOT NULL,
    approved_by_user_id VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    rejection_reason    TEXT,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 9: announcements
-- ============================================================
CREATE TABLE IF NOT EXISTS announcements (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    title           TEXT            NOT NULL,
    category        VARCHAR(30)     NOT NULL CHECK (category IN (
                        'Emergency Alert', 'Evacuation Order', 'Safety Announcement'
                    )),
    target_state    TEXT            NOT NULL,
    target_districts TEXT[]         NOT NULL DEFAULT '{}',
    severity        VARCHAR(15)     NOT NULL CHECK (severity IN ('Critical', 'High', 'Medium', 'Low')),
    content         TEXT            NOT NULL,
    channels        TEXT[]          NOT NULL DEFAULT '{}',
    issued_by       TEXT            NOT NULL,
    timestamp       TIMESTAMPTZ     NOT NULL,
    active          BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table (mobile): assistance_requests
-- Citizen-submitted emergency Rescue / Medical assistance requests.
-- Public display ID format: SOS-YYYY-NNN (e.g. SOS-2026-001)
-- ============================================================
CREATE TABLE IF NOT EXISTS assistance_requests (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id          VARCHAR(30)     UNIQUE,          -- Public-facing clean ID (SOS-2026-001)
    request_type        VARCHAR(30)     NOT NULL DEFAULT 'Rescue' CHECK (request_type IN (
                            'Rescue', 'Medical Assistance', 'Other'
                        )),
    disaster_type       VARCHAR(30),                     -- Optional related hazard (Flood, Landslide, ...)
    description         TEXT            NOT NULL,
    location            TEXT            NOT NULL,
    lat                 NUMERIC(10, 6)  NOT NULL,
    lng                 NUMERIC(10, 6)  NOT NULL,
    people_affected     INT             NOT NULL DEFAULT 1 CHECK (people_affected >= 0),
    media_urls          TEXT[]          NOT NULL DEFAULT '{}',
    reporter_user_id    VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    reporter_contact    TEXT,
    linked_incident_id  VARCHAR(60)     REFERENCES incidents(id) ON DELETE SET NULL,
    status              VARCHAR(20)     NOT NULL DEFAULT 'Pending' CHECK (status IN (
                            'Pending', 'Acknowledged', 'Dispatched', 'Resolved', 'Cancelled'
                        )),
    priority            VARCHAR(15)     NOT NULL DEFAULT 'High' CHECK (priority IN ('Critical', 'High', 'Medium', 'Low')),
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table (mobile): evacuation_routes
-- AI-recommended evacuation routes surfaced on the disaster map.
-- The geometry (`points`) is stored as JSONB: [{"lat":..,"lng":..}, ...]
-- ============================================================
CREATE TABLE IF NOT EXISTS evacuation_routes (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name                TEXT            NOT NULL,
    destination_name    TEXT,
    destination_poi_id  VARCHAR(60)     REFERENCES map_pois(id) ON DELETE SET NULL,
    origin_lat          NUMERIC(10, 6),
    origin_lng          NUMERIC(10, 6),
    distance_km         NUMERIC(6, 2),
    eta_minutes         INT,
    safety_level        VARCHAR(15)     NOT NULL DEFAULT 'Safe' CHECK (safety_level IN ('Safe', 'Caution', 'Avoid')),
    recommendation      TEXT,                            -- Short AI rationale for the route
    points              JSONB           NOT NULL DEFAULT '[]'::jsonb,
    is_active           BOOLEAN         NOT NULL DEFAULT TRUE,
    generated_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table (mobile): device_tokens
-- FCM push tokens registered per citizen device.
-- ============================================================
CREATE TABLE IF NOT EXISTS device_tokens (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    user_id         VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    token           TEXT            NOT NULL UNIQUE,
    platform        VARCHAR(15)     NOT NULL DEFAULT 'android' CHECK (platform IN ('android', 'ios', 'web')),
    is_active       BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Tables (mobile, Supabase-managed): disaster-alert fan-out
-- Backed by Supabase Edge Functions (send-disaster-alert,
-- send-targeted-notification) + Realtime. Declared here so the schema is a
-- complete record of the database the mobile app relies on.
-- ============================================================
CREATE TABLE IF NOT EXISTS disaster_alerts (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    title           TEXT            NOT NULL,
    message         TEXT            NOT NULL,
    severity        VARCHAR(15)     NOT NULL DEFAULT 'High' CHECK (severity IN ('Critical', 'High', 'Medium', 'Low')),
    disaster_type   VARCHAR(30),
    target_state    TEXT,
    target_district TEXT,
    lat             NUMERIC(10, 6),
    lng             NUMERIC(10, 6),
    radius_km       NUMERIC(6, 2),
    issued_by       TEXT,
    is_active       BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notification_logs (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    alert_id        VARCHAR(60)     REFERENCES disaster_alerts(id) ON DELETE CASCADE,
    user_id         VARCHAR(50),
    channel         VARCHAR(20)     NOT NULL DEFAULT 'push',
    status          VARCHAR(20)     NOT NULL DEFAULT 'sent',
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Tables (mobile, Supabase-managed): voice matching
-- Backed by Supabase Realtime + edge functions (match-users,
-- gen-agora-tokens). Column shapes match the mobile MatchingService.
-- ============================================================
CREATE TABLE IF NOT EXISTS user_availability (
    user_id         VARCHAR(50)     PRIMARY KEY,
    role            VARCHAR(20),                              -- 'requester' | 'helper'
    is_available    BOOLEAN         NOT NULL DEFAULT FALSE,
    last_active     TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS matching_queue (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    user_id         VARCHAR(50)     NOT NULL,
    role            VARCHAR(20),
    status          VARCHAR(20)     NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'matched', 'cancelled')),
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS voice_rooms (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    room_id         TEXT            NOT NULL,                 -- Agora channel name
    requester_id    VARCHAR(50)     NOT NULL,
    helper_id       VARCHAR(50)     NOT NULL,
    requester_uid   INT,                                      -- Agora numeric uid
    helper_uid      INT,
    status          VARCHAR(20)     NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'cancelled')),
    is_ai           BOOLEAN         NOT NULL DEFAULT FALSE,
    agora_token     TEXT,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    ended_at        TIMESTAMPTZ
);

-- ============================================================
-- Table 9: incident_logs
-- ============================================================
CREATE TABLE IF NOT EXISTS incident_logs (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    incident_id     VARCHAR(60)     NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    actor_user_id   VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    actor           TEXT            NOT NULL,
    actor_role      TEXT,
    actor_agency    TEXT,
    action          TEXT            NOT NULL,
    detail          TEXT,
    logged_at       TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 10: ai_recommendations
-- ============================================================
CREATE TABLE IF NOT EXISTS ai_recommendations (
    id             VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    entity_type    VARCHAR(20)     NOT NULL CHECK (entity_type IN ('team', 'resource', 'incident')),
    entity_id      VARCHAR(60)     NOT NULL,
    action_text    TEXT            NOT NULL DEFAULT '',
    rationale      TEXT            NOT NULL DEFAULT '',
    confidence     INT             NOT NULL DEFAULT 0 CHECK (confidence BETWEEN 0 AND 100),
    risk_level     VARCHAR(15)     NOT NULL DEFAULT 'Medium'
                   CHECK (risk_level IN ('Low', 'Medium', 'High', 'Critical')),
    stream_status  VARCHAR(20)     NOT NULL DEFAULT 'complete'
                   CHECK (stream_status IN ('pending', 'streaming', 'complete', 'error')),
    model_used     TEXT            NOT NULL DEFAULT 'rule-based-v1',
    stream_token   TEXT,
    is_streaming   BOOLEAN         NOT NULL DEFAULT FALSE,
    generated_at   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    completed_at   TIMESTAMPTZ,
    is_active      BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Table 11: notifications
-- ============================================================
CREATE TABLE IF NOT EXISTS notifications (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    title           TEXT            NOT NULL,
    message         TEXT            NOT NULL,
    type            VARCHAR(20)     NOT NULL CHECK (type IN ('critical', 'high', 'warning', 'info', 'success')),
    category        VARCHAR(50)     NOT NULL DEFAULT 'System' CHECK (category IN ('Incident', 'Mission', 'Resource', 'System', 'Advisory')),
    link            TEXT,
    is_read         BOOLEAN         NOT NULL DEFAULT false,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Indexes
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_incidents_severity       ON incidents(severity);
CREATE INDEX IF NOT EXISTS idx_incidents_status         ON incidents(status);
CREATE INDEX IF NOT EXISTS idx_incidents_district       ON incidents(district);
CREATE INDEX IF NOT EXISTS idx_incidents_state          ON incidents(state);
CREATE INDEX IF NOT EXISTS idx_incidents_type           ON incidents(type);
CREATE INDEX IF NOT EXISTS idx_incidents_occurred_at    ON incidents(occurred_at);
CREATE INDEX IF NOT EXISTS idx_incidents_display_id     ON incidents(display_id);

CREATE INDEX IF NOT EXISTS idx_rescue_teams_status      ON rescue_teams(status);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_agency      ON rescue_teams(agency);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_incident    ON rescue_teams(assigned_incident_id);
CREATE INDEX IF NOT EXISTS idx_rescue_teams_display_id  ON rescue_teams(display_id);

CREATE INDEX IF NOT EXISTS idx_missions_status          ON missions(status);
CREATE INDEX IF NOT EXISTS idx_missions_incident        ON missions(incident_id);
CREATE INDEX IF NOT EXISTS idx_missions_team            ON missions(assigned_team_id);
CREATE INDEX IF NOT EXISTS idx_missions_priority        ON missions(priority);
CREATE INDEX IF NOT EXISTS idx_missions_display_id      ON missions(display_id);

CREATE INDEX IF NOT EXISTS idx_resource_items_status    ON resource_items(status);
CREATE INDEX IF NOT EXISTS idx_resource_items_category  ON resource_items(category);

CREATE INDEX IF NOT EXISTS idx_resource_req_status      ON resource_requests(status);
CREATE INDEX IF NOT EXISTS idx_resource_req_urgency     ON resource_requests(urgency);
CREATE INDEX IF NOT EXISTS idx_resource_req_district    ON resource_requests(district);

CREATE INDEX IF NOT EXISTS idx_announcements_active     ON announcements(active);
CREATE INDEX IF NOT EXISTS idx_announcements_severity   ON announcements(severity);

CREATE INDEX IF NOT EXISTS idx_map_pois_category        ON map_pois(category);
CREATE INDEX IF NOT EXISTS idx_map_pois_status          ON map_pois(status);

CREATE INDEX IF NOT EXISTS idx_incident_logs_incident   ON incident_logs(incident_id);
CREATE INDEX IF NOT EXISTS idx_incident_logs_logged_at  ON incident_logs(logged_at DESC);

CREATE INDEX IF NOT EXISTS idx_ai_rec_entity            ON ai_recommendations(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_ai_rec_active            ON ai_recommendations(is_active);

CREATE INDEX IF NOT EXISTS idx_assistance_status        ON assistance_requests(status);
CREATE INDEX IF NOT EXISTS idx_assistance_type          ON assistance_requests(request_type);
CREATE INDEX IF NOT EXISTS idx_assistance_reporter      ON assistance_requests(reporter_user_id);
CREATE INDEX IF NOT EXISTS idx_assistance_contact       ON assistance_requests(reporter_contact);

CREATE INDEX IF NOT EXISTS idx_evac_routes_active       ON evacuation_routes(is_active);
CREATE INDEX IF NOT EXISTS idx_evac_routes_safety       ON evacuation_routes(safety_level);

CREATE INDEX IF NOT EXISTS idx_device_tokens_user       ON device_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_active     ON device_tokens(is_active);
CREATE INDEX IF NOT EXISTS idx_disaster_alerts_active   ON disaster_alerts(is_active);
CREATE INDEX IF NOT EXISTS idx_notification_logs_alert  ON notification_logs(alert_id);
CREATE INDEX IF NOT EXISTS idx_matching_queue_status    ON matching_queue(status);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_status       ON voice_rooms(status);

-- ============================================================
-- Permissions & Role Grants
-- ============================================================
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;

-- ============================================================
-- Row Level Security (RLS) & Policies
-- ============================================================
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE map_pois ENABLE ROW LEVEL SECURITY;
ALTER TABLE resource_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE rescue_teams ENABLE ROW LEVEL SECURITY;
ALTER TABLE missions ENABLE ROW LEVEL SECURITY;
ALTER TABLE resource_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE announcements ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_recommendations ENABLE ROW LEVEL SECURITY;

-- Service role full access
DROP POLICY IF EXISTS "service_role_all_users" ON users;
CREATE POLICY "service_role_all_users" ON users FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_incidents" ON incidents;
CREATE POLICY "service_role_all_incidents" ON incidents FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_map_pois" ON map_pois;
CREATE POLICY "service_role_all_map_pois" ON map_pois FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_resource_items" ON resource_items;
CREATE POLICY "service_role_all_resource_items" ON resource_items FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_rescue_teams" ON rescue_teams;
CREATE POLICY "service_role_all_rescue_teams" ON rescue_teams FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_missions" ON missions;
CREATE POLICY "service_role_all_missions" ON missions FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_resource_requests" ON resource_requests;
CREATE POLICY "service_role_all_resource_requests" ON resource_requests FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_announcements" ON announcements;
CREATE POLICY "service_role_all_announcements" ON announcements FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_incident_logs" ON incident_logs;
CREATE POLICY "service_role_all_incident_logs" ON incident_logs FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_all_ai_rec" ON ai_recommendations;
CREATE POLICY "service_role_all_ai_rec" ON ai_recommendations FOR ALL TO service_role USING (true) WITH CHECK (true);

-- Authenticated full access
DROP POLICY IF EXISTS "auth_all_users" ON users;
CREATE POLICY "auth_all_users" ON users FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_incidents" ON incidents;
CREATE POLICY "auth_all_incidents" ON incidents FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_map_pois" ON map_pois;
CREATE POLICY "auth_all_map_pois" ON map_pois FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_resource_items" ON resource_items;
CREATE POLICY "auth_all_resource_items" ON resource_items FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_rescue_teams" ON rescue_teams;
CREATE POLICY "auth_all_rescue_teams" ON rescue_teams FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_missions" ON missions;
CREATE POLICY "auth_all_missions" ON missions FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_resource_requests" ON resource_requests;
CREATE POLICY "auth_all_resource_requests" ON resource_requests FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_announcements" ON announcements;
CREATE POLICY "auth_all_announcements" ON announcements FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_incident_logs" ON incident_logs;
CREATE POLICY "auth_all_incident_logs" ON incident_logs FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_ai_rec" ON ai_recommendations;
CREATE POLICY "auth_all_ai_rec" ON ai_recommendations FOR ALL TO authenticated USING (true) WITH CHECK (true);

-- Anonymous client policies
DROP POLICY IF EXISTS "anon_all_users" ON users;
CREATE POLICY "anon_all_users" ON users FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_incidents" ON incidents;
CREATE POLICY "anon_all_incidents" ON incidents FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_map_pois" ON map_pois;
CREATE POLICY "anon_all_map_pois" ON map_pois FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_resource_items" ON resource_items;
CREATE POLICY "anon_all_resource_items" ON resource_items FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_rescue_teams" ON rescue_teams;
CREATE POLICY "anon_all_rescue_teams" ON rescue_teams FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_missions" ON missions;
CREATE POLICY "anon_all_missions" ON missions FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_resource_requests" ON resource_requests;
CREATE POLICY "anon_all_resource_requests" ON resource_requests FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_announcements" ON announcements;
CREATE POLICY "anon_all_announcements" ON announcements FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_incident_logs" ON incident_logs;
CREATE POLICY "anon_all_incident_logs" ON incident_logs FOR ALL TO anon USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_ai_rec" ON ai_recommendations;
CREATE POLICY "anon_all_ai_rec" ON ai_recommendations FOR ALL TO anon USING (true) WITH CHECK (true);

ALTER TABLE warehouses ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_warehouses" ON warehouses;
CREATE POLICY "service_role_all_warehouses" ON warehouses FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_warehouses" ON warehouses;
CREATE POLICY "auth_all_warehouses" ON warehouses FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_warehouses" ON warehouses;
CREATE POLICY "anon_all_warehouses" ON warehouses FOR ALL TO anon USING (true) WITH CHECK (true);

-- Notifications Policies
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_notifications" ON notifications;
CREATE POLICY "service_role_all_notifications" ON notifications FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_notifications" ON notifications;
CREATE POLICY "auth_all_notifications" ON notifications FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_notifications" ON notifications;
CREATE POLICY "anon_all_notifications" ON notifications FOR ALL TO anon USING (true) WITH CHECK (true);

-- Assistance Requests Policies
ALTER TABLE assistance_requests ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_assistance" ON assistance_requests;
CREATE POLICY "service_role_all_assistance" ON assistance_requests FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_assistance" ON assistance_requests;
CREATE POLICY "auth_all_assistance" ON assistance_requests FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_assistance" ON assistance_requests;
CREATE POLICY "anon_all_assistance" ON assistance_requests FOR ALL TO anon USING (true) WITH CHECK (true);

-- Evacuation Routes Policies
ALTER TABLE evacuation_routes ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_evac_routes" ON evacuation_routes;
CREATE POLICY "service_role_all_evac_routes" ON evacuation_routes FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "auth_all_evac_routes" ON evacuation_routes;
CREATE POLICY "auth_all_evac_routes" ON evacuation_routes FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_evac_routes" ON evacuation_routes;
CREATE POLICY "anon_all_evac_routes" ON evacuation_routes FOR ALL TO anon USING (true) WITH CHECK (true);

-- Mobile Supabase-managed tables: enable RLS with all-access policies
-- (mirrors the existing project convention; edge functions use service_role).
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'device_tokens', 'disaster_alerts',
        'notification_logs', 'user_availability', 'matching_queue', 'voice_rooms'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', t);
        EXECUTE format('DROP POLICY IF EXISTS "service_role_all_%1$s" ON %1$I;', t);
        EXECUTE format('CREATE POLICY "service_role_all_%1$s" ON %1$I FOR ALL TO service_role USING (true) WITH CHECK (true);', t);
        EXECUTE format('DROP POLICY IF EXISTS "auth_all_%1$s" ON %1$I;', t);
        EXECUTE format('CREATE POLICY "auth_all_%1$s" ON %1$I FOR ALL TO authenticated USING (true) WITH CHECK (true);', t);
        EXECUTE format('DROP POLICY IF EXISTS "anon_all_%1$s" ON %1$I;', t);
        EXECUTE format('CREATE POLICY "anon_all_%1$s" ON %1$I FOR ALL TO anon USING (true) WITH CHECK (true);', t);
    END LOOP;
END $$;

-- ============================================================
-- Supabase Storage: Avatars & Profile Photos Bucket
-- ============================================================
INSERT INTO storage.buckets (id, name, public)
VALUES ('avatars', 'avatars', true)
ON CONFLICT (id) DO NOTHING;

DROP POLICY IF EXISTS "Public Access Avatars" ON storage.objects;
CREATE POLICY "Public Access Avatars" ON storage.objects FOR SELECT USING (bucket_id = 'avatars');

DROP POLICY IF EXISTS "Public Insert Avatars" ON storage.objects;
CREATE POLICY "Public Insert Avatars" ON storage.objects FOR INSERT WITH CHECK (bucket_id = 'avatars');

DROP POLICY IF EXISTS "Public Update Avatars" ON storage.objects;
CREATE POLICY "Public Update Avatars" ON storage.objects FOR UPDATE USING (bucket_id = 'avatars');

-- ============================================================
-- Supabase Storage: Citizen Report Media Bucket (mobile uploads)
-- ============================================================
INSERT INTO storage.buckets (id, name, public)
VALUES ('citizen_reports', 'citizen_reports', true)
ON CONFLICT (id) DO NOTHING;

DROP POLICY IF EXISTS "Public Access citizen_reports" ON storage.objects;
CREATE POLICY "Public Access citizen_reports" ON storage.objects FOR SELECT USING (bucket_id = 'citizen_reports');

DROP POLICY IF EXISTS "Public Insert citizen_reports" ON storage.objects;
CREATE POLICY "Public Insert citizen_reports" ON storage.objects FOR INSERT WITH CHECK (bucket_id = 'citizen_reports');


