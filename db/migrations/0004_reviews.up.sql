-- CheckoutLens migration 0004 (Phase 7): reviewer decisions on findings
-- (architecture Appendix A1 `reviews`). A review records a person's judgement of
-- a finding; it never changes the finding, its evidence or its confidence.

BEGIN;

CREATE TABLE reviews (
    id                   bigserial PRIMARY KEY,
    run_id               uuid NOT NULL,
    finding_fingerprint  text NOT NULL,
    reviewer             text NOT NULL CHECK (length(reviewer) BETWEEN 1 AND 100),
    decision             text NOT NULL CHECK (decision IN (
                             'agree_observed',          -- the evidence shows what the finding says
                             'disagree_false_positive', -- the evidence does not support it
                             'needs_more_evidence')),
    note                 text CHECK (note IS NULL OR length(note) <= 2000),
    created_at           timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (run_id, finding_fingerprint)
        REFERENCES findings(run_id, fingerprint) ON DELETE CASCADE
);
CREATE INDEX reviews_finding_idx ON reviews (run_id, finding_fingerprint, created_at);

COMMIT;
