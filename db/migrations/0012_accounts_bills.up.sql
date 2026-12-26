-- CheckoutLens migration 0012 (approved 24 Dec 2026): people who sign in, and the bills they paste.
-- Every check has an owner. A bill holds only the lines its owner confirmed, after names, phone
-- numbers and addresses were removed; the pasted text itself is never stored. Bills expire.
BEGIN;
CREATE TABLE users (
    id           uuid PRIMARY KEY,
    -- Google's stable id for the person. NULL only for the one local owner account that the
    -- setup key opens before Google sign-in is configured.
    google_sub   text UNIQUE,
    email        text,
    name         text NOT NULL,
    role         text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    active       boolean NOT NULL DEFAULT true,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE sessions (
    token_hash text PRIMARY KEY,               -- SHA-256 of the cookie; the cookie is not stored
    user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX sessions_user_idx ON sessions (user_id);
CREATE INDEX sessions_expiry_idx ON sessions (expires_at);

CREATE TABLE bill_checks (
    id            uuid PRIMARY KEY,
    user_id       uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    shop          text NOT NULL,
    result        jsonb NOT NULL,
    total_paise   bigint NOT NULL,
    added_paise   bigint NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    verdict       text CHECK (verdict IN ('right', 'wrong')),
    verdict_note  text,
    verdict_at    timestamptz
);
CREATE INDEX bill_checks_user_idx ON bill_checks (user_id, created_at DESC);
CREATE INDEX bill_checks_expiry_idx ON bill_checks (expires_at);

-- Demo-shop checks belong to whoever started them. NULL: started from a script with the setup key.
ALTER TABLE audit_runs ADD COLUMN user_id uuid REFERENCES users (id) ON DELETE SET NULL;
CREATE INDEX audit_runs_user_idx ON audit_runs (user_id, created_at DESC);
COMMIT;
