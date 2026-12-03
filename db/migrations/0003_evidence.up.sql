-- CheckoutLens migration 0003 (Phase 6): evidence records and evidence crops
-- (architecture §8, Appendix A3). Evidence rows are written in the run's single
-- final transaction, with the findings they belong to.

BEGIN;

ALTER TABLE artefacts DROP CONSTRAINT artefacts_kind_check;
ALTER TABLE artefacts ADD CONSTRAINT artefacts_kind_check
    CHECK (kind IN ('screenshot', 'aria', 'network', 'trace', 'crop'));

CREATE TABLE evidence (
    id                   bigserial PRIMARY KEY,
    run_id               uuid NOT NULL,
    attempt              integer NOT NULL,
    finding_fingerprint  text NOT NULL,
    kind                 text NOT NULL
                         CHECK (kind IN ('screenshot_crop', 'dom_extract', 'timer_probe')),
    -- An expired crop is deleted by the retention job; the record (text, bbox,
    -- hash) stays, so a report can say the image has expired.
    artefact_path        text REFERENCES artefacts(path) ON DELETE SET NULL,
    sha256               text CHECK (sha256 IS NULL OR length(sha256) = 64),
    redaction_version    text,
    payload              jsonb NOT NULL,
    FOREIGN KEY (run_id, finding_fingerprint)
        REFERENCES findings(run_id, fingerprint) ON DELETE CASCADE,
    CHECK (kind <> 'screenshot_crop' OR sha256 IS NOT NULL)
);
CREATE INDEX evidence_finding_idx ON evidence (run_id, finding_fingerprint);

COMMIT;
