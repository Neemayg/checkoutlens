# Backup and recovery

Status: scripts and a round-trip test exist and run in CI against a throwaway stack. Nothing here
has been run against a production deployment, because there is none.

## What is backed up

| Data | Where it lives | In the backup |
|---|---|---|
| Database (targets, runs, jobs, steps, findings, evidence records, reviews, evaluations, guard events, migration list) | Postgres volume | `pg_dump -Fc` |
| Evidence files (redacted crops, DOM extracts and the like) | `artefacts` volume | tar of the volume |
| Secrets (`.env`, `CL_ADMIN_TOKEN`, DB password, `CL_BROWSER_TOKEN`) | Operator's secret store | **Not** in the backup, on purpose |

Secrets stay out so a stolen backup does not carry the keys to the running service. Store them in
the operator's password manager; losing them means issuing new ones, not restoring old ones.

## How a backup is made

`CL_BACKUP_PASSPHRASE_FILE=/secure/path bash scripts/backup.sh [dir]`

- One file, `cl-backup-<UTC>.tar.gpg`, plus a `.sha256` of it, both mode 600.
- Inside: `db.dump`, `artefacts.tar` and `manifest.json` (format version, time, per-table row counts,
  migration names, SHA-256 of both payloads, and artefact rows whose file had already expired, and rows whose file is missing although it should exist).
- The whole archive is encrypted with GnuPG symmetric AES-256 before it touches the output
  directory. The passphrase must be at least 20 characters and live somewhere other than the backups.
- Evidence files are already redacted before they are stored (see `docs/security-verification.md`);
  encryption is a second layer, not the first.

## Retention

`python3 scripts/backup_retention.py <dir> [--apply]` keeps the newest backup of each of the last
7 days, 4 ISO weeks and 6 months (adjustable). The newest backup is always kept. It prints what it
would delete unless `--apply` is given, and refuses to run if the directory holds any file it does not
recognise. The policy is unit-tested (`tests/test_backup_retention.py`).

Retention of evidence inside the product (artefact `expires_at`) is separate; a restored database
brings back whatever rows existed at backup time, including rows whose files had already expired.

The manifest is derived from the dump itself, so audits running during a backup cannot make it disagree
with the dump. A row whose file is missing and whose retention time has NOT passed is lost evidence:
`backup.sh` still writes the backup but exits 3 and prints a warning, and `restore.sh` fails on it unless
the operator sets `CL_RESTORE_ACCEPT_LOSS=1`. `restore.sh` also refuses a backup that has no `.sha256`
next to it (`CL_RESTORE_WITHOUT_SIDECAR=1` overrides that).

## Recovery procedure

Restoring never overwrites the live database.

1. Stop writers: `docker compose ... stop api worker`.
2. `CL_ARTEFACT_OWNER=<uid>:<gid> CL_BACKUP_PASSPHRASE_FILE=... bash scripts/restore.sh <backup.tar.gpg> <new_db_name> <new_artefacts_dir>`
   It checks the file's checksum, decrypts, verifies the payload hashes against the manifest, restores
   into a new database, then checks that migrations and every table's row count match the manifest
   and that every artefact file present has the recorded SHA-256.
   `CL_ARTEFACT_OWNER` is the uid:gid the containers run as (`docker compose exec api id -u` and `-g`).
   Without it the restored evidence belongs to whoever ran the script, and the app cannot read it.
3. Read the report. Any mismatch aborts with a non-zero exit and the scratch database is removed
   when `pg_restore` itself fails.
4. Point `POSTGRES_DB` (or `DATABASE_URL`) and the artefacts volume at the restored copies, start
   `api` and `worker`, and run one audit against PatternLab to confirm end to end.
5. Keep the damaged original until the restored copy has been used successfully.

Also tested: the restored artefacts are readable and writable by the app's own user, in a container
started with that uid:gid (`scripts/stack_backup_test.sh`, review finding REL-10).

Failure behaviour that is tested: wrong passphrase, a damaged file, and an attempt to restore over the
live database are all refused (`scripts/stack_backup_test.sh`).

## Objectives (targets to design to, not measured results)

- RPO: up to the interval between backups. A daily backup means up to 24 hours of audits can be lost.
  Audits are re-runnable, which is why daily is a reasonable starting point; run it more often if
  review decisions matter more than that.
- RTO: restore time scales with data size. With the demo-sized dataset the CI round trip finishes
  within seconds; there is no production-sized figure, and none should be quoted.

## What is not covered

- Off-site copies. The script writes to a directory; copying it elsewhere (and to a different
  failure domain from the database host) is the operator's job.
- A scheduled backup. Nothing is scheduled; add a timer on the host when deploying.
- Point-in-time recovery (WAL archiving). Out of scope for a single-node deployment of this size.
- A restore drill on real data. Do one before relying on this, and repeat it periodically.
