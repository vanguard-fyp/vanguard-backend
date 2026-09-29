-- =============================================================================
-- Migration: 20260925_assistance_and_evac_routes.sql
-- Description:
-- 1. Add media_urls column to incidents (citizen photo/video evidence)
-- 2. Create assistance_requests table (citizen emergency Rescue / Medical requests)
-- 3. Create evacuation_routes table (AI-recommended evacuation routes for the map)
-- 4. Indexes + RLS policies for the two new tables
-- =============================================================================

-- 1. Citizen media evidence on incidents ------------------------------------
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS media_urls TEXT[] NOT NULL DEFAULT '{}';

-- 2. assistance_requests -----------------------------------------------------
CREATE TABLE IF NOT EXISTS assistance_requests (
    id                  VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    display_id          VARCHAR(30)     UNIQUE,
    request_type        VARCHAR(30)     NOT NULL DEFAULT 'Rescue' CHECK (request_type IN (
                            'Rescue', 'Medical Assistance', 'Other'
                        )),
    disaster_type       VARCHAR(30),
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

-- 3. evacuation_routes -------------------------------------------------------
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
    recommendation      TEXT,
    points              JSONB           NOT NULL DEFAULT '[]'::jsonb,
    is_active           BOOLEAN         NOT NULL DEFAULT TRUE,
    generated_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- 4. Indexes -----------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_assistance_status        ON assistance_requests(status);
CREATE INDEX IF NOT EXISTS idx_assistance_type          ON assistance_requests(request_type);
CREATE INDEX IF NOT EXISTS idx_assistance_reporter      ON assistance_requests(reporter_user_id);
CREATE INDEX IF NOT EXISTS idx_assistance_contact       ON assistance_requests(reporter_contact);
CREATE INDEX IF NOT EXISTS idx_evac_routes_active       ON evacuation_routes(is_active);
CREATE INDEX IF NOT EXISTS idx_evac_routes_safety       ON evacuation_routes(safety_level);

-- 5. RLS + policies ----------------------------------------------------------
ALTER TABLE assistance_requests ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_assistance" ON assistance_requests;
CREATE POLICY "service_role_all_assistance" ON assistance_requests FOR ALL TO service_role USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "auth_all_assistance" ON assistance_requests;
CREATE POLICY "auth_all_assistance" ON assistance_requests FOR ALL TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "anon_all_assistance" ON assistance_requests;
CREATE POLICY "anon_all_assistance" ON assistance_requests FOR ALL TO anon USING (true) WITH CHECK (true);

ALTER TABLE evacuation_routes ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_evac_routes" ON evacuation_routes;
CREATE POLICY "service_role_all_evac_routes" ON evacuation_routes FOR ALL TO service_role USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "auth_all_evac_routes" ON evacuation_routes;
CREATE POLICY "auth_all_evac_routes" ON evacuation_routes FOR ALL TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "anon_all_evac_routes" ON evacuation_routes;
CREATE POLICY "anon_all_evac_routes" ON evacuation_routes FOR ALL TO anon USING (true) WITH CHECK (true);

-- Grants (mirror schema.sql defaults) ---------------------------------------
GRANT ALL ON assistance_requests TO anon, authenticated, service_role;
GRANT ALL ON evacuation_routes  TO anon, authenticated, service_role;
