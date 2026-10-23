-- =============================================================================
-- Migration: 20261023_schema_tidy
--
-- 1. matching_queue: unused. Matching (match_users_atomic) reads
--    user_availability and writes voice_rooms; the mobile app no longer
--    writes this table. It has no rows.
-- 2. announcements.target_state: TEXT -> VARCHAR(50), like every other state
--    column (values are canonical state names, validated on write).
-- 3. incident_logs: every step of an incident requisition is now logged with
--    the officer who did it. Adds the two actions that had no value yet:
--    'Resource Rejected' and 'Resource Delivered'.
--
-- Idempotent.
-- =============================================================================

-- 1 ---------------------------------------------------------------------------
DROP TABLE IF EXISTS matching_queue;

-- 2 ---------------------------------------------------------------------------
ALTER TABLE announcements ALTER COLUMN target_state TYPE VARCHAR(50);

-- 3 ---------------------------------------------------------------------------
ALTER TABLE incident_logs DROP CONSTRAINT IF EXISTS incident_logs_action_check;
ALTER TABLE incident_logs ADD CONSTRAINT incident_logs_action_check CHECK (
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
);
