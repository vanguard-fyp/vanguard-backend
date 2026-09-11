-- =============================================================================
-- Migration: 20260911_notifications.sql
-- Description: Adds the notifications table for system-wide alert feeds
-- =============================================================================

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

CREATE INDEX IF NOT EXISTS idx_notifications_is_read ON notifications (is_read);
CREATE INDEX IF NOT EXISTS idx_notifications_created_at ON notifications (created_at DESC);

ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "auth_all_notifications" ON notifications;
CREATE POLICY "auth_all_notifications" ON notifications FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "anon_all_notifications" ON notifications;
CREATE POLICY "anon_all_notifications" ON notifications FOR ALL TO anon USING (true) WITH CHECK (true);

-- Initial seed data
INSERT INTO notifications (id, title, message, type, category, link, is_read, created_at) VALUES
(
    'notif-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'CRITICAL: River Danger Level Breached',
    'Sungai Kelantan exceeded danger level (11.20m). Flood response teams deployed to Kota Bharu.',
    'critical',
    'Incident',
    '/situational/incident-management',
    false,
    NOW() - INTERVAL '3 minutes'
),
(
    'notif-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    'SAR Evacuation Underway',
    'SMART Strike Force Bravo mobilized for extraction mission at Batu 14 Hulu Langat.',
    'high',
    'Mission',
    '/coordination/rescue-operations',
    false,
    NOW() - INTERVAL '12 minutes'
),
(
    'notif-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    'Emergency Resupply Requisition',
    'REQ-901: 1,500 food packs awaiting allocation review for Kota Bharu evacuation center.',
    'warning',
    'Resource',
    '/coordination/resource-management',
    false,
    NOW() - INTERVAL '25 minutes'
),
(
    'notif-2026-0004-8b3d-4c71-9e12-a1b2c3d4e004',
    'Level 2 State Response Activated',
    'State Disaster Management Committee Pahang activated District Emergency Operations Center.',
    'info',
    'System',
    '/dashboard',
    true,
    NOW() - INTERVAL '1 hour'
);
