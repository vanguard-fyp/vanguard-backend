-- =============================================================================
-- Migration: 20261018_system_settings
--
-- Operational thresholds that a System Administrator can tune at runtime
-- (System Administration → Operational thresholds). Each row overrides one
-- built-in default (app/services/system/settings_service.py); a missing row
-- means "use the default", so this migration changes no behaviour by itself.
-- The row records who last changed the setting and when.
--
-- Backend-only, like the AI tables: RLS on, nothing granted to anon or
-- authenticated; the backend uses the service role. Idempotent.
-- =============================================================================

CREATE TABLE IF NOT EXISTS system_settings (
    key VARCHAR(64) PRIMARY KEY,
    value JSONB NOT NULL,
    updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE system_settings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON system_settings FROM anon, authenticated;
DROP POLICY IF EXISTS "service_role_all_system_settings" ON system_settings;
CREATE POLICY "service_role_all_system_settings" ON system_settings
    FOR ALL TO service_role USING (true) WITH CHECK (true);
