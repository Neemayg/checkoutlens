-- CheckoutLens migration 0002 (Phase 3): audit runs, steps, artefacts and
-- findings, with attempt-scoped rows and idempotency (architecture §5, §12).

BEGIN;

CREATE TABLE audit_runs (
    id                 uuid PRIMARY KEY,
    target_id          text NOT NULL REFERENCES targets(id),
    journey_id         text NOT NULL,
    journey_version    integer NOT NULL,
    scenario_id        text,
    devices            text[] NOT NULL,
    status             text NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed')),
    failure_reason     text,
    current_attempt    integer NOT NULL DEFAULT 0,
    completed_attempt  integer,
    idempotency_key    text NOT NULL UNIQUE,
    created_at         timestamptz NOT NULL DEFAULT now(),
    finished_at        timestamptz
);

ALTER TABLE jobs
    ADD CONSTRAINT jobs_run_fk FOREIGN KEY (run_id) REFERENCES audit_runs(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX jobs_one_per_run ON jobs (run_id);

-- Steps are written only in the run's single final transaction, so a crashed
-- attempt leaves no rows. Reports read only steps of completed_attempt.
CREATE TABLE audit_steps (
    id           bigserial PRIMARY KEY,
    run_id       uuid NOT NULL REFERENCES audit_runs(id) ON DELETE CASCADE,
    attempt      integer NOT NULL,
    device       text NOT NULL,
    idx          integer NOT NULL,
    op           text NOT NULL,
    stage        text,
    redacted_url text NOT NULL,
    ts           timestamptz NOT NULL,
    record       jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (run_id, attempt, device, idx)
);

CREATE TABLE device_runs (
    run_id            uuid NOT NULL REFERENCES audit_runs(id) ON DELETE CASCADE,
    attempt           integer NOT NULL,
    device            text NOT NULL,
    status            text NOT NULL CHECK (status IN ('succeeded', 'partial', 'failed')),
    boundary_reached  boolean NOT NULL,
    failure_reason    text,
    network           jsonb NOT NULL DEFAULT '[]'::jsonb,  -- redacted metadata, no headers
    PRIMARY KEY (run_id, attempt, device)
);

CREATE TABLE artefacts (
    id                 bigserial PRIMARY KEY,
    run_id             uuid NOT NULL REFERENCES audit_runs(id) ON DELETE CASCADE,
    attempt            integer NOT NULL,
    device             text NOT NULL,
    kind               text NOT NULL CHECK (kind IN ('screenshot', 'aria', 'network', 'trace')),
    path               text NOT NULL UNIQUE,
    sha256             text NOT NULL CHECK (length(sha256) = 64),
    bytes              integer NOT NULL,
    redaction_version  text NOT NULL,
    contains_trace     boolean NOT NULL DEFAULT false,
    expires_at         timestamptz NOT NULL   -- always set (architecture §11)
);
CREATE INDEX artefacts_expiry_idx ON artefacts (expires_at);

CREATE TABLE findings (
    id           bigserial PRIMARY KEY,
    run_id       uuid NOT NULL REFERENCES audit_runs(id) ON DELETE CASCADE,
    attempt      integer NOT NULL,
    fingerprint  text NOT NULL,
    pattern      text NOT NULL,
    device       text NOT NULL,
    stage        text,
    payload      jsonb NOT NULL,
    UNIQUE (run_id, fingerprint)
);

ALTER TABLE guard_events DROP CONSTRAINT guard_events_kind_check;
ALTER TABLE guard_events ADD CONSTRAINT guard_events_kind_check CHECK (kind IN (
    'blocked_request', 'unexpected_nav', 'blocked_ip', 'blocked_host', 'denied_method',
    'submit_outside_allowlist', 'popup'));
ALTER TABLE guard_events
    ADD CONSTRAINT guard_events_run_fk FOREIGN KEY (run_id) REFERENCES audit_runs(id) ON DELETE CASCADE;

COMMIT;
