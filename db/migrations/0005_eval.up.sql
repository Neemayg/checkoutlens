-- CheckoutLens migration 0005 (Phase 8): evaluation results, one row per
-- harness run. Dev and held-out results are separate rows and are shown in
-- separate tables; no combined score is stored.
BEGIN;
CREATE TABLE eval_runs (
    id                bigserial PRIMARY KEY,
    split             text NOT NULL CHECK (split IN ('dev', 'heldout', 'real_world')),
    harness_version   text NOT NULL,
    detector_version  text NOT NULL,
    summary           jsonb NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX eval_runs_split_idx ON eval_runs (split, created_at DESC);
COMMIT;
