BEGIN;
DROP TABLE evidence;
DELETE FROM artefacts WHERE kind = 'crop';
ALTER TABLE artefacts DROP CONSTRAINT artefacts_kind_check;
ALTER TABLE artefacts ADD CONSTRAINT artefacts_kind_check
    CHECK (kind IN ('screenshot', 'aria', 'network', 'trace'));
COMMIT;
