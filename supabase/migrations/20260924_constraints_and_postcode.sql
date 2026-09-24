-- =============================================================================
-- Migration: 20260924_constraints_and_postcode.sql
-- Description:
-- 1. Allow 'Archived' in incidents.status check constraint
-- 2. Allow 'Deleted' in rescue_teams.status check constraint
-- 3. Add postcode column to incidents table
-- 4. Add rejection_reason and approved_by_user_id columns to resource_requests table
-- =============================================================================

-- 1. Update incidents status check constraint to include 'Archived'
ALTER TABLE incidents DROP CONSTRAINT IF EXISTS incidents_status_check;
ALTER TABLE incidents ADD CONSTRAINT incidents_status_check 
    CHECK (status IN ('Unverified', 'Verified', 'Responding', 'Resolved', 'Rejected', 'Archived'));

-- 2. Add postcode column to incidents (NOT NULL)
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS postcode VARCHAR(10) NOT NULL DEFAULT '50000';

-- 3. Update rescue_teams status check constraint to include 'Deleted'
ALTER TABLE rescue_teams DROP CONSTRAINT IF EXISTS rescue_teams_status_check;
ALTER TABLE rescue_teams ADD CONSTRAINT rescue_teams_status_check 
    CHECK (status IN ('Available', 'Deployed', 'En Route', 'Off Duty', 'Deleted'));

-- 4. Add rejection_reason, approved_by_user_id, and request_user_id to resource_requests, and remove approved_by/requestor_name
ALTER TABLE resource_requests ADD COLUMN IF NOT EXISTS rejection_reason TEXT;
ALTER TABLE resource_requests ADD COLUMN IF NOT EXISTS approved_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE resource_requests ADD COLUMN IF NOT EXISTS request_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE resource_requests DROP COLUMN IF EXISTS approved_by;
ALTER TABLE resource_requests DROP COLUMN IF EXISTS requestor_name;

-- 5. Add equipment to rescue_teams
ALTER TABLE rescue_teams ADD COLUMN IF NOT EXISTS equipment TEXT[] NOT NULL DEFAULT '{}';

-- 6. Create warehouses table if not exists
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

-- 7. Add warehouse_id to resource_items and drop warehouse_location
ALTER TABLE resource_items ADD COLUMN IF NOT EXISTS warehouse_id VARCHAR(60) REFERENCES warehouses(id) ON DELETE CASCADE;
ALTER TABLE resource_items DROP COLUMN IF EXISTS warehouse_location;

-- 8. Add updated_at to all operational tables
ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE map_pois ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE resource_items ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE rescue_teams ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE missions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE resource_requests ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NULL;

-- 9. Storage bucket for avatars / profile uploads
INSERT INTO storage.buckets (id, name, public)
VALUES ('avatars', 'avatars', true)
ON CONFLICT (id) DO NOTHING;

DROP POLICY IF EXISTS "Public Access Avatars" ON storage.objects;
CREATE POLICY "Public Access Avatars" ON storage.objects FOR SELECT USING (bucket_id = 'avatars');

DROP POLICY IF EXISTS "Public Insert Avatars" ON storage.objects;
CREATE POLICY "Public Insert Avatars" ON storage.objects FOR INSERT WITH CHECK (bucket_id = 'avatars');

DROP POLICY IF EXISTS "Public Update Avatars" ON storage.objects;
CREATE POLICY "Public Update Avatars" ON storage.objects FOR UPDATE USING (bucket_id = 'avatars');
