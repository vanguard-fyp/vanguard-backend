-- =============================================================================
-- Migration: 20261016_voice_room_ai_context.sql
-- Description: Handover notes from the AI emergency-call assistant.
--   When a caller asks the AI for a human, agent/nodes/call/handover.py writes
--   what the AI learned (location, hazard type, what the caller said, what the
--   AI advised) to the AI room's ai_context before closing it. The human
--   helper's call screen reads the requester's latest handed-over AI room so
--   the caller does not have to repeat themselves.
-- =============================================================================

ALTER TABLE voice_rooms
    ADD COLUMN IF NOT EXISTS ai_context JSONB;

COMMENT ON COLUMN voice_rooms.ai_context IS
    'AI handover notes {location, hazard_type, caller_said[], ai_advised, handed_over_at}; set only on AI rooms that were handed over to a human.';

-- Helper lookup: latest handed-over AI room for a requester.
CREATE INDEX IF NOT EXISTS idx_voice_rooms_requester_ai_context
    ON voice_rooms (requester_id, created_at DESC)
    WHERE is_ai = TRUE AND ai_context IS NOT NULL;

NOTIFY pgrst, 'reload schema';
