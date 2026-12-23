-- CheckoutLens migration 0010 (review DET-12): page text kept in the database (step records,
-- evidence text) expires with the run's files instead of living until the audit is deleted.
BEGIN;
ALTER TABLE audit_runs ADD COLUMN text_expires_at timestamptz;
-- Runs finished before this migration get the same 30 days, counted from when they finished.
UPDATE audit_runs SET text_expires_at = finished_at + interval '30 days'
    WHERE finished_at IS NOT NULL;
CREATE INDEX audit_runs_text_expiry_idx ON audit_runs (text_expires_at)
    WHERE text_expires_at IS NOT NULL;
COMMIT;
