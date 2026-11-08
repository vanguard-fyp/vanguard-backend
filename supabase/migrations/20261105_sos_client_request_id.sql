-- =============================================================================
-- Migration: 20261105_sos_client_request_id
--
-- An SOS made offline can reach the API by two routes: through a flood sensor,
-- and from the phone's own queue once it is back online. Both carry the ID the
-- phone gave the request, so officers only ever see one SOS.
--
-- Additive and idempotent.
-- =============================================================================

ALTER TABLE assistance_requests ADD COLUMN IF NOT EXISTS client_request_id UUID;
CREATE UNIQUE INDEX IF NOT EXISTS uq_assistance_client_request_id
    ON assistance_requests(client_request_id)
    WHERE client_request_id IS NOT NULL;
