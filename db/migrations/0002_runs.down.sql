BEGIN;
ALTER TABLE guard_events DROP CONSTRAINT IF EXISTS guard_events_run_fk;
DELETE FROM guard_events WHERE kind = 'popup';
ALTER TABLE guard_events DROP CONSTRAINT IF EXISTS guard_events_kind_check;
ALTER TABLE guard_events ADD CONSTRAINT guard_events_kind_check CHECK (kind IN (
    'blocked_request', 'unexpected_nav', 'blocked_ip', 'blocked_host', 'denied_method',
    'submit_outside_allowlist'));
DROP TABLE IF EXISTS findings;
DROP TABLE IF EXISTS artefacts;
DROP TABLE IF EXISTS device_runs;
DROP TABLE IF EXISTS audit_steps;
DROP INDEX IF EXISTS jobs_one_per_run;
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_run_fk;
DROP TABLE IF EXISTS audit_runs;
COMMIT;
