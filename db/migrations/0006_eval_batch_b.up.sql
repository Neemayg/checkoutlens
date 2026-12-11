-- CheckoutLens migration 0006 (Phase 10): a second held-out batch gets its own split
-- label, so its results are never mixed into the first held-out batch's.
BEGIN;
ALTER TABLE eval_runs DROP CONSTRAINT eval_runs_split_check;
ALTER TABLE eval_runs ADD CONSTRAINT eval_runs_split_check
    CHECK (split IN ('dev', 'heldout', 'heldout_b', 'real_world'));
COMMIT;
