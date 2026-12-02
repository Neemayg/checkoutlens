-- CheckoutLens migration 0001 (Phase 0): targets, jobs, guard_events.
-- audit_runs and evidence tables arrive in Phase 3; jobs.run_id gets its
-- foreign key then.

BEGIN;

CREATE TABLE targets (
    id                 text PRIMARY KEY,
    name               text NOT NULL,
    kind               text NOT NULL CHECK (kind IN ('patternlab', 'own_site', 'third_party_public')),
    base_url           text NOT NULL,
    allowed_hosts      text[] NOT NULL DEFAULT '{}',
    cdn_hosts          text[] NOT NULL DEFAULT '{}',
    capture_patterns   text[] NOT NULL DEFAULT '{}',
    enabled            boolean NOT NULL DEFAULT false,
    robots_checked_at  timestamptz,
    tos_note           text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    -- Decision 6: third-party targets stay disabled until the full G3
    -- security gate passes. A later, reviewed migration is the only way to
    -- lift this.
    CONSTRAINT third_party_disabled_until_g3
        CHECK (kind <> 'third_party_public' OR enabled = false)
);

INSERT INTO targets (id, name, kind, base_url, allowed_hosts, enabled)
VALUES ('tgt_patternlab', 'PatternLab (local)', 'patternlab',
        'http://patternlab:3000', ARRAY['patternlab'], true);

CREATE TABLE jobs (
    id            uuid PRIMARY KEY,
    run_id        uuid NOT NULL,
    target_id     text NOT NULL REFERENCES targets(id),
    state         text NOT NULL DEFAULT 'queued'
                  CHECK (state IN ('queued', 'leased', 'done', 'dead')),
    attempt       integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_attempts  integer NOT NULL DEFAULT 2 CHECK (max_attempts BETWEEN 1 AND 5),
    lease_owner   text,
    lease_until   timestamptz,
    heartbeat_at  timestamptz,
    last_error    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT lease_fields_consistent
        CHECK ((state = 'leased') = (lease_owner IS NOT NULL AND lease_until IS NOT NULL))
);

CREATE INDEX jobs_claim_idx ON jobs (state, lease_until, created_at);
-- At most one active (leased) job per target.
CREATE UNIQUE INDEX jobs_one_active_per_target ON jobs (target_id) WHERE state = 'leased';

CREATE TABLE guard_events (
    id         bigserial PRIMARY KEY,
    run_id     uuid NOT NULL,
    attempt    integer NOT NULL,
    device     text NOT NULL,
    step_idx   integer,
    kind       text NOT NULL CHECK (kind IN (
                   'blocked_request', 'unexpected_nav', 'blocked_ip', 'blocked_host',
                   'denied_method', 'submit_outside_allowlist')),
    detail     text,  -- must be redacted before insert (no headers, cookies, tokens)
    ts         timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX guard_events_run_idx ON guard_events (run_id, attempt);

COMMIT;
