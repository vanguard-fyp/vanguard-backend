-- =============================================================================
-- Migration: 20260925_mobile_integration_tables.sql
-- Description: Tables the mobile citizen app depends on (per the mobile-backend
--   integration plan). All additive — safe to run on an existing database.
--   1. emergency_contacts  (per-citizen personal contacts, Supabase-direct)
--   2. device_tokens       (FCM push tokens, G5)
--   3. disaster_alerts / notification_logs (Supabase-managed fan-out, G6)
--   4. user_availability / matching_queue / voice_rooms (voice matching, G10)
--   5. Indexes + RLS all-access policies (project convention)
-- =============================================================================

-- 1. emergency_contacts ------------------------------------------------------
CREATE TABLE IF NOT EXISTS emergency_contacts (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    user_id         VARCHAR(50)     NOT NULL,
    name            TEXT            NOT NULL,
    phone_number    TEXT            NOT NULL,
    relationship    TEXT,
    avatar_url      TEXT,
    is_primary      BOOLEAN         NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- 2. device_tokens -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS device_tokens (
    id              VARCHAR(60)     PRIMARY KEY DEFAULT gen_random_uuid()::text,
    user_id         VARCHAR(50)     REFERENCES users(id) ON DELETE SET NULL,
    token           TEXT            NOT NULL UNIQUE,
    platform        VARCHAR(15)     NOT NULL DEFAULT 'android' CHECK (platform IN ('android', 'ios', 'web')),
    is_active       BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- 3. disaster-alert fan-out --------------------------------------------------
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

-- 4. voice matching ----------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_availability (
    user_id         VARCHAR(50)     PRIMARY KEY,
    status          VARCHAR(20)     NOT NULL DEFAULT 'offline' CHECK (status IN ('available', 'busy', 'offline')),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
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
    channel_name    TEXT            NOT NULL,
    status          VARCHAR(20)     NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ended')),
    is_ai_room      BOOLEAN         NOT NULL DEFAULT FALSE,
    created_by      VARCHAR(50),
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    ended_at        TIMESTAMPTZ
);

-- 5. Indexes -----------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_emergency_contacts_user  ON emergency_contacts(user_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_user       ON device_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_device_tokens_active     ON device_tokens(is_active);
CREATE INDEX IF NOT EXISTS idx_disaster_alerts_active   ON disaster_alerts(is_active);
CREATE INDEX IF NOT EXISTS idx_notification_logs_alert  ON notification_logs(alert_id);
CREATE INDEX IF NOT EXISTS idx_matching_queue_status    ON matching_queue(status);
CREATE INDEX IF NOT EXISTS idx_voice_rooms_status       ON voice_rooms(status);

-- 6. RLS + all-access policies (project convention) --------------------------
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'emergency_contacts', 'device_tokens', 'disaster_alerts',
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
        EXECUTE format('GRANT ALL ON %I TO anon, authenticated, service_role;', t);
    END LOOP;
END $$;

-- citizen-report media Storage bucket (mobile uploads) ----------------------
INSERT INTO storage.buckets (id, name, public)
VALUES ('citizen_reports', 'citizen_reports', true)
ON CONFLICT (id) DO NOTHING;

DROP POLICY IF EXISTS "Public Access citizen_reports" ON storage.objects;
CREATE POLICY "Public Access citizen_reports" ON storage.objects FOR SELECT USING (bucket_id = 'citizen_reports');
DROP POLICY IF EXISTS "Public Insert citizen_reports" ON storage.objects;
CREATE POLICY "Public Insert citizen_reports" ON storage.objects FOR INSERT WITH CHECK (bucket_id = 'citizen_reports');
