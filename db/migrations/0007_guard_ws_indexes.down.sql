BEGIN;
DROP INDEX IF EXISTS evidence_artefact_idx;
DROP INDEX IF EXISTS artefacts_run_idx;
DELETE FROM guard_events WHERE kind = 'websocket_blocked';
ALTER TABLE guard_events DROP CONSTRAINT guard_events_kind_check;
ALTER TABLE guard_events ADD CONSTRAINT guard_events_kind_check CHECK (kind IN (
    'blocked_request', 'unexpected_nav', 'blocked_ip', 'blocked_host', 'denied_method',
    'submit_outside_allowlist', 'popup'));
COMMIT;
