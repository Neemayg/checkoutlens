-- CheckoutLens migration 0009 (review REL-11): remember what an Idempotency-Key was first used
-- for, so reusing it with a different request is refused instead of silently returning the old run.
BEGIN;
ALTER TABLE audit_runs ADD COLUMN request_hash text;
COMMIT;
