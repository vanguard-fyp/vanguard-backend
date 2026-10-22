-- =============================================================================
-- Migration: 20261022_push_notifications
--
-- Base for citizen push notifications. The API only queues jobs; the worker in
-- cloud/push_worker (Cloud Run / Cloud Functions) loads the matching device
-- tokens, sends through FCM and writes the counts back to the job.
--
--   1. device_tokens: the device's area (only with the citizen's consent) so
--      area alerts can be targeted; devices without a signed-in user allowed.
--   2. push_jobs: one row per push (announcement, AI prediction, manual), with
--      its target, status and delivery counts. Backend-only (service role).
--   3. announcements in the Realtime publication (live lists on web and mobile).
--
-- Additive and idempotent.
-- =============================================================================

-- 1. device_tokens -------------------------------------------------------------
ALTER TABLE device_tokens ALTER COLUMN user_id DROP NOT NULL;
ALTER TABLE device_tokens
    ADD COLUMN IF NOT EXISTS state VARCHAR(50),
    ADD COLUMN IF NOT EXISTS district VARCHAR(50),
    ADD COLUMN IF NOT EXISTS administrative_area_id UUID REFERENCES administrative_areas(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS lat NUMERIC(10, 6),
    ADD COLUMN IF NOT EXISTS lng NUMERIC(10, 6),
    ADD COLUMN IF NOT EXISTS location_updated_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_device_tokens_area ON device_tokens(state, district) WHERE is_active;
CREATE INDEX IF NOT EXISTS idx_device_tokens_point ON device_tokens(lat, lng) WHERE is_active AND lat IS NOT NULL;

-- 2. push_jobs -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS push_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('announcement', 'prediction', 'manual')),
    source_id TEXT,                    -- announcement id / prediction id
    dedupe_key TEXT NOT NULL UNIQUE,   -- the same push is never queued twice
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    data JSONB NOT NULL DEFAULT '{}'::jsonb,   -- FCM data (deep link), string values
    severity VARCHAR(10) CHECK (severity IS NULL OR severity IN ('Critical', 'High', 'Medium', 'Low')),
    is_advisory BOOLEAN NOT NULL DEFAULT FALSE, -- AI prediction, not an official order
    target JSONB NOT NULL,             -- {"type": "State"|"District"|"Radius"|"All", ...}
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
    expires_at TIMESTAMPTZ,            -- the worker does not send after this
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    dispatched_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_push_jobs_pending ON push_jobs(created_at)
    WHERE status IN ('queued', 'dispatched', 'dispatch_failed');
CREATE INDEX IF NOT EXISTS idx_push_jobs_kind ON push_jobs(kind, created_at DESC);

DROP TRIGGER IF EXISTS trg_set_updated_at ON push_jobs;
CREATE TRIGGER trg_set_updated_at BEFORE UPDATE ON push_jobs
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

ALTER TABLE push_jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON push_jobs FROM anon, authenticated;
DROP POLICY IF EXISTS "service_role_all_push_jobs" ON push_jobs;
CREATE POLICY "service_role_all_push_jobs" ON push_jobs
    FOR ALL TO service_role USING (true) WITH CHECK (true);

-- 3. Realtime ------------------------------------------------------------------
DO $$ BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE announcements;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
