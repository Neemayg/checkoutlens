-- CheckoutLens migration 0011: what a running audit is doing now, for the results page.
-- A device and a stage name only, never page content. Replaced as the run moves on.
BEGIN;
ALTER TABLE audit_runs ADD COLUMN progress jsonb;
COMMIT;
