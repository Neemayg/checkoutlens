-- CheckoutLens migration 0007 (independent review fixes):
--  * guard events may record a neutralised WebSocket (change A);
--  * indexes for the retention sweep and evidence lookups (review REL-11, REL-12).
BEGIN;
ALTER TABLE guard_events DROP CONSTRAINT guard_events_kind_check;
ALTER TABLE guard_events ADD CONSTRAINT guard_events_kind_check CHECK (kind IN (
    'blocked_request', 'unexpected_nav', 'blocked_ip', 'blocked_host', 'denied_method',
    'submit_outside_allowlist', 'popup', 'websocket_blocked'));
CREATE INDEX artefacts_run_idx ON artefacts (run_id);
CREATE INDEX evidence_artefact_idx ON evidence (artefact_path);
COMMIT;
