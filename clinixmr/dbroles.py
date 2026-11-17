"""Least-privilege PostgreSQL roles for the two application processes (printed by `manage.py print_db_grants`, verified by clinixmr/tests/test_postgres.py in CI).

Why: the triggers in `dbguards` stop mistakes and application-level attacks, but whoever OWNS a table can drop them. If the web server and the worker connect as the role that ran the
migrations, a compromise of either process can rewrite audit history and machine results. So:

  owner role   (not used at run time)  runs migrations; owns every table and trigger.
  web role     the web server: reads everything; creates cases, documents, jobs and users; may NOT insert machine results (artefacts, runs, findings); may append audit events but
               never change or delete them; may not delete anything except sessions and case access grants; has no DDL and no TRIGGER privilege.
  worker role  the worker: reads everything; inserts machine results and audit events; updates job and document state and takes row locks on cases; creates follow-up jobs;
               may not touch accounts, sessions or audit history; no deletes; no DDL, no TRIGGER.

Database users with LOGIN are created by the deployment (with passwords from the secret manager) and made members of these roles; this module only defines what the roles may do.
"""
from django.apps import apps

WRITE_ONCE_RESULTS = ("processing_recognitionartifact", "processing_analysisrun", "processing_finding")
AUDIT = "audit_auditevent"
REVIEW = "processing_reviewdecision"                                                # human decisions: written by the web role (a reviewer), append-only, never by the worker
WEB_DELETE = ("django_session", "cases_caseaccess")
WORKER_UPDATE = ("processing_job", "documents_document", "cases_case")            # cases_case: SELECT ... FOR UPDATE needs UPDATE privilege (the per-case lock)
WORKER_INSERT = WRITE_ONCE_RESULTS + (AUDIT, "processing_job")


def all_tables():
    return sorted({m._meta.db_table for m in apps.get_models()})


def _q(name):
    return '"%s"' % name.replace('"', '""')


def grant_statements(web_role, worker_role):
    tables = all_tables()
    web, worker = _q(web_role), _q(worker_role)
    out = []
    for role in (web, worker):
        out += ["REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %s" % role, "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %s" % role,
                "GRANT USAGE ON SCHEMA public TO %s" % role, "GRANT SELECT ON ALL TABLES IN SCHEMA public TO %s" % role, "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %s" % role]
    for t in tables:
        if t in WRITE_ONCE_RESULTS:
            continue                                                                  # the web role reads results; only the worker writes them
        if t in (AUDIT, REVIEW):
            out.append("GRANT INSERT ON %s TO %s" % (_q(t), web))
        else:
            out.append("GRANT INSERT, UPDATE ON %s TO %s" % (_q(t), web))
    out += ["GRANT DELETE ON %s TO %s" % (_q(t), web) for t in WEB_DELETE if t in tables]
    out += ["GRANT INSERT ON %s TO %s" % (_q(t), worker) for t in WORKER_INSERT if t in tables]
    out += ["GRANT UPDATE ON %s TO %s" % (_q(t), worker) for t in WORKER_UPDATE if t in tables]
    return out
