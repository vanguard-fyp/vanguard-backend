-- =============================================================================
-- Migration: 20261013_resource_request_flow
--
-- Two different supply flows share resource_requests:
--
--   requisition   : depot -> one incident
--                   Pending Approval -> Approved (stock reserved/deducted)
--                   -> Dispatched (left the depot) -> Delivered (at the incident)
--   replenishment : supplier -> depot (no incident)
--                   Pending Approval -> Approved (order placed, stock unchanged)
--                   -> Dispatched (in transit) -> Delivered (received; stock added)
--
-- Previously the type was a "[DEPOT REPLENISHMENT]" tag inside the
-- justification text and replenishment stock was added on approval. This adds
-- an explicit request_type, the supplier, and the dispatch / delivery times.
-- Existing tagged rows are backfilled. Idempotent. Run AFTER 20261012.
-- =============================================================================

ALTER TABLE resource_requests
    ADD COLUMN IF NOT EXISTS request_type VARCHAR(15) NOT NULL DEFAULT 'requisition',
    ADD COLUMN IF NOT EXISTS supplier TEXT,
    ADD COLUMN IF NOT EXISTS dispatched_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMPTZ;

ALTER TABLE resource_requests DROP CONSTRAINT IF EXISTS chk_resource_request_type;
ALTER TABLE resource_requests ADD CONSTRAINT chk_resource_request_type
    CHECK (request_type IN ('requisition', 'replenishment'));

UPDATE resource_requests
SET request_type = 'replenishment'
WHERE request_type = 'requisition'
  AND justification ILIKE '%REPLENISHMENT%';

CREATE INDEX IF NOT EXISTS idx_resource_req_type ON resource_requests(request_type);
