-- =============================================================================
-- Migration: 20261103_iot_sensor_readings
--
-- Flood sensor nodes upload their readings directly to the API over Wi-Fi.
--
--   1. iot_nodes: one row per node, created on its first upload, with its latest
--      state for the dashboard.
--   2. sensor_readings: every reading. A node's seq restarts at boot, so a reading
--      is identified by (node_id, boot_id, seq) and retries never duplicate it.
--
-- Backend-only (service role). Additive and idempotent.
-- =============================================================================

-- 1. iot_nodes -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS iot_nodes (
    node_id INT PRIMARY KEY CHECK (node_id BETWEEN 0 AND 65535),
    name TEXT,
    last_seen_at TIMESTAMPTZ,
    last_level_mm INT,
    last_status SMALLINT CHECK (last_status BETWEEN 0 AND 3),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE iot_nodes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON iot_nodes FROM anon, authenticated;
DROP POLICY IF EXISTS "service_role_all_iot_nodes" ON iot_nodes;
CREATE POLICY "service_role_all_iot_nodes" ON iot_nodes
    FOR ALL TO service_role USING (true) WITH CHECK (true);

-- 2. sensor_readings -----------------------------------------------------------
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
CREATE INDEX IF NOT EXISTS idx_sensor_readings_node_time ON sensor_readings(node_id, recorded_at DESC);

ALTER TABLE sensor_readings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON sensor_readings FROM anon, authenticated;
DROP POLICY IF EXISTS "service_role_all_sensor_readings" ON sensor_readings;
CREATE POLICY "service_role_all_sensor_readings" ON sensor_readings
    FOR ALL TO service_role USING (true) WITH CHECK (true);
