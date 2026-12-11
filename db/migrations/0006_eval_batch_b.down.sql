BEGIN;
DELETE FROM eval_runs WHERE split = 'heldout_b';
ALTER TABLE eval_runs DROP CONSTRAINT eval_runs_split_check;
ALTER TABLE eval_runs ADD CONSTRAINT eval_runs_split_check
    CHECK (split IN ('dev', 'heldout', 'real_world'));
COMMIT;
