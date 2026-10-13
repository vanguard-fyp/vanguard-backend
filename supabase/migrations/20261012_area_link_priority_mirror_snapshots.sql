-- =============================================================================
-- Migration: 20261012_area_link_priority_mirror_snapshots
--
-- 1. incidents.district holds the most precise place name the officer knows
--    (e.g. "Mentakab"); the canonical administrative district is
--    incidents.administrative_area_id, which the backend resolves from the pin
--    on create and whenever the pin moves. An earlier draft of this migration
--    added a separate incidents.locality column; it is dropped again here.
--    Incidents without an area link are backfilled by (state, district) name.
--
-- 2. incidents.ai_priority_score is a read cache of the incident's latest
--    usable assessment (incident_assessments is the source of truth). A trigger
--    now keeps it in step inside the same transaction as the assessment write,
--    using the same "usable" rule as the API (completed / partial /
--    insufficient_evidence). Existing rows are backfilled.
--
-- 3. Impact snapshots record CONFIRMED figures only: no snapshot is written
--    while the affected population is marked unknown (its stored 0 is a schema
--    default, not an observation), so the confirmed progression chart never
--    shows a fake zero.
--
-- Run AFTER 20261011_drop_ai_recommendations.sql. Idempotent.
-- =============================================================================

-- 1 -------------------------------------------------------------------------
ALTER TABLE incidents DROP COLUMN IF EXISTS locality;

UPDATE incidents i
SET administrative_area_id = a.id
FROM administrative_areas a
WHERE i.administrative_area_id IS NULL
  AND lower(trim(a.state)) = lower(trim(i.state))
  AND lower(trim(a.district)) = lower(trim(i.district));

-- 2 -------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION mirror_assessment_priority() RETURNS TRIGGER AS $$
DECLARE
    v_score NUMERIC(5, 2);
BEGIN
    -- Latest usable run for this incident (by version) decides the cached score.
    SELECT a.priority_score INTO v_score
    FROM incident_assessments a
    WHERE a.incident_id = NEW.incident_id
      AND a.status IN ('completed', 'partial', 'insufficient_evidence')
      AND a.priority_score IS NOT NULL
    ORDER BY a.version DESC
    LIMIT 1;

    IF FOUND THEN
        UPDATE incidents SET ai_priority_score = v_score
        WHERE id = NEW.incident_id AND ai_priority_score IS DISTINCT FROM v_score;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public;

DROP TRIGGER IF EXISTS trg_assessment_priority_mirror ON incident_assessments;
CREATE TRIGGER trg_assessment_priority_mirror
AFTER INSERT OR UPDATE OF status, priority_score ON incident_assessments
FOR EACH ROW
WHEN (NEW.status IN ('completed', 'partial', 'insufficient_evidence') AND NEW.priority_score IS NOT NULL)
EXECUTE FUNCTION mirror_assessment_priority();

-- Backfill: every incident with a usable assessment gets that run's score.
UPDATE incidents i
SET ai_priority_score = latest.priority_score
FROM (
    SELECT DISTINCT ON (incident_id) incident_id, priority_score
    FROM incident_assessments
    WHERE status IN ('completed', 'partial', 'insufficient_evidence')
      AND priority_score IS NOT NULL
    ORDER BY incident_id, version DESC
) latest
WHERE i.id = latest.incident_id
  AND i.ai_priority_score IS DISTINCT FROM latest.priority_score;

-- 3 -------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION record_incident_impact() RETURNS TRIGGER AS $$ BEGIN
IF COALESCE(NEW.field_verification ->> 'affected_population', '') = 'unknown' THEN
    RETURN NULL;
END IF;
INSERT INTO incident_impact_snapshots (
        incident_id,
        affected_population,
        casualties_count
    )
VALUES (
        NEW.id,
        NEW.affected_population,
        NEW.casualties_count
    );
RETURN NULL;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public;

-- Snapshot triggers. The update trigger also fires when the affected population
-- changes from unknown to reported.
DROP TRIGGER IF EXISTS trg_impact_snapshot_update ON incidents;
CREATE TRIGGER trg_impact_snapshot_update
AFTER
UPDATE OF affected_population,
    casualties_count,
    field_verification ON incidents FOR EACH ROW
    WHEN (
        OLD.affected_population IS DISTINCT FROM NEW.affected_population
        OR OLD.casualties_count IS DISTINCT FROM NEW.casualties_count
        OR (OLD.field_verification ->> 'affected_population') IS DISTINCT FROM
           (NEW.field_verification ->> 'affected_population')
    ) EXECUTE FUNCTION record_incident_impact();
