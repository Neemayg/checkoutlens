BEGIN;
DROP INDEX IF EXISTS audit_runs_text_expiry_idx;
ALTER TABLE audit_runs DROP COLUMN IF EXISTS text_expires_at;
COMMIT;
