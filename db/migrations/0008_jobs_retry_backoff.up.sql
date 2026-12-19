-- REL-07: a retryable failure no longer re-runs immediately. A queued job with a not_before time
-- in the future is skipped by the claim until that time passes.
BEGIN;
ALTER TABLE jobs ADD COLUMN not_before timestamptz;
COMMIT;
