-- ============================================================
-- Migration: add recommended_personnel to missions
-- Requirement 3.9 (Rescue Coordination Agent): store the
-- recommended personnel-to-deploy count as a nullable integer
-- on the missions table.
-- Idempotent: safe to re-run.
-- ============================================================

-- Column add is naturally idempotent via IF NOT EXISTS.
ALTER TABLE missions
    ADD COLUMN IF NOT EXISTS recommended_personnel INT;

-- ADD CONSTRAINT is NOT idempotent, so guard it: only add the
-- CHECK constraint if a constraint of this name does not already
-- exist on the table.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_recommended_personnel'
          AND conrelid = 'missions'::regclass
    ) THEN
        ALTER TABLE missions
            ADD CONSTRAINT chk_recommended_personnel
            CHECK (recommended_personnel IS NULL OR recommended_personnel >= 0);
    END IF;
END $$;
