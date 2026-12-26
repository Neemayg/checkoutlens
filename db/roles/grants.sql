-- CheckoutLens database roles, step 3 of 3: table privileges. Run as cl_migrator after the
-- migrations, every time (idempotent). Built from the SQL the application actually issues:
--   API    queue.enqueue (audit_runs, jobs), reviews insert, and reads for the dashboard/report.
--   worker queue.claim/heartbeat/commit/fail (jobs, audit_runs) and the result tables, plus
--          evidence retention (DELETE on artefacts and audit_runs).
-- A new table gets NO access for either role until it is added here; tests/test_db_roles.py
-- fails until every table has an explicit decision.
\set ON_ERROR_STOP on

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, cl_api, cl_worker, cl_backup;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, cl_api, cl_worker, cl_backup;

-- cl_api -----------------------------------------------------------------------------------
GRANT SELECT ON artefacts, audit_runs, audit_steps, device_runs, eval_runs, evidence, findings,
                guard_events, jobs, reviews, targets TO cl_api;
GRANT INSERT ON audit_runs, jobs, reviews TO cl_api;
-- Accounts and pasted bills (migration 0012) belong to the API alone.
GRANT SELECT, INSERT, DELETE ON sessions, bill_checks TO cl_api;
GRANT SELECT, INSERT ON users TO cl_api;
GRANT UPDATE (google_sub, email, name, role, active, last_seen_at) ON users TO cl_api;
GRANT UPDATE (verdict, verdict_note, verdict_at) ON bill_checks TO cl_api;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO cl_api;

-- cl_worker --------------------------------------------------------------------------------
GRANT SELECT ON artefacts, audit_runs, audit_steps, device_runs, evidence, findings,
                guard_events, jobs, targets TO cl_worker;
GRANT INSERT ON artefacts, audit_runs, audit_steps, device_runs, evidence, findings,
                guard_events, jobs TO cl_worker;
GRANT UPDATE ON audit_runs, jobs TO cl_worker;
-- Text retention (review DET-12) blanks these two columns and nothing else.
GRANT UPDATE (record) ON audit_steps TO cl_worker;
GRANT UPDATE (payload) ON evidence TO cl_worker;
GRANT DELETE ON artefacts, audit_runs, audit_steps, device_runs, evidence, findings,
                guard_events TO cl_worker;
-- Retention only: the worker can delete expired bills and sessions but can read nothing in them
-- except the expiry date. It has no access to users.
GRANT SELECT (expires_at), DELETE ON bill_checks, sessions TO cl_worker;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO cl_worker;

-- Not granted to either application role, on purpose: targets (write), eval_runs (write),
-- reviews (worker), cl_migrations_applied, and every DDL right. Targets and the evaluation
-- summary are changed by an operator with the owner role.
-- cl_backup holds pg_read_all_data (bootstrap.sql); nothing is granted here.
