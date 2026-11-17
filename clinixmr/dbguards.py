"""Database-enforced immutability and relational integrity (architecture F.7, section "Integrity beyond foreign keys").

The application already refuses to update machine results in Python (`WriteOnce`, `AuditEvent`). That protects against our own mistakes in our own code paths. These triggers protect
against everything else that reaches the database through the application's connection: a raw `UPDATE`, a queryset method that bypasses `save()`, a future migration or script,
an SQL injection. They are installed by migrations (one set of statements per database: PostgreSQL for production, SQLite for local development and the unit tests), so they are part
of the schema, and `tests` assert that they fire.

What they do NOT do: a database role that OWNS the tables (the migration role) can drop a trigger or disable it. Production must run the web and worker processes as a role that does
not own the tables and has no TRIGGER/DDL privilege (docs/platform/P3_SECURITY.md has the grants). Without that separation, these triggers stop mistakes and application-level
attacks, not an attacker who has the owner's credentials.

Rules
  write-once rows (no UPDATE, no DELETE, no TRUNCATE):   audit_auditevent, processing_recognitionartifact, processing_analysisrun, processing_finding
  document identity:  the uploaded bytes' identity (case, kind, type, size, sha256, storage key, uploader, upload time) never changes; the encounter, once set, never changes;
                      a document row is never deleted; its workflow state and status may change
  encounter:          its case never changes; an encounter is never deleted while it exists
  same-case rules:    a document's encounter belongs to the document's case; a finding's case is its run's case; a job's document belongs to the job's case
"""
from django.db import connection

WRITE_ONCE = {
    "audit_auditevent": "audit events are append-only",
    "processing_recognitionartifact": "recognition artefacts are write-once",
    "processing_analysisrun": "analysis runs are write-once",
    "processing_finding": "findings are write-once",
}
REVIEW_TABLE = "processing_reviewdecision"           # installed by processing migration 0004, not by 0003 (the table does not exist yet when 0003 runs)
REVIEW_MESSAGE = "review decisions are append-only"
DOCUMENT_IDENTITY = ("id", "case_id", "kind", "file_type", "media_type", "size", "sha256", "storage_key", "uploaded_by_id", "uploaded_at")
NAMES = []          # every trigger created, for removal and for tests


def _sqlite(tables=None):
    out = []
    for table, msg in WRITE_ONCE.items():
        if tables and table not in tables:
            continue
        for op in ("UPDATE", "DELETE"):
            out.append("CREATE TRIGGER cmx_%s_no_%s BEFORE %s ON %s BEGIN SELECT RAISE(ABORT, '%s'); END" % (table, op.lower(), op, table, msg))
    changed = " OR ".join("NEW.%s IS NOT OLD.%s" % (c, c) for c in DOCUMENT_IDENTITY)
    out += [
        "CREATE TRIGGER cmx_document_identity BEFORE UPDATE ON documents_document WHEN %s OR (OLD.encounter_id IS NOT NULL AND NEW.encounter_id IS NOT OLD.encounter_id) "
        "BEGIN SELECT RAISE(ABORT, 'a stored document keeps its identity'); END" % changed,
        "CREATE TRIGGER cmx_document_no_delete BEFORE DELETE ON documents_document BEGIN SELECT RAISE(ABORT, 'documents are not deleted by the application'); END",
        "CREATE TRIGGER cmx_encounter_case_fixed BEFORE UPDATE ON cases_encounter WHEN NEW.case_id IS NOT OLD.case_id BEGIN SELECT RAISE(ABORT, 'an encounter stays in its case'); END",
        "CREATE TRIGGER cmx_document_same_case_insert BEFORE INSERT ON documents_document WHEN NEW.encounter_id IS NOT NULL AND "
        "(SELECT case_id FROM cases_encounter WHERE id = NEW.encounter_id) IS NOT NEW.case_id BEGIN SELECT RAISE(ABORT, 'the encounter belongs to another case'); END",
        "CREATE TRIGGER cmx_document_same_case_update BEFORE UPDATE OF encounter_id ON documents_document WHEN NEW.encounter_id IS NOT NULL AND "
        "(SELECT case_id FROM cases_encounter WHERE id = NEW.encounter_id) IS NOT NEW.case_id BEGIN SELECT RAISE(ABORT, 'the encounter belongs to another case'); END",
        "CREATE TRIGGER cmx_finding_same_case BEFORE INSERT ON processing_finding WHEN (SELECT case_id FROM processing_analysisrun WHERE id = NEW.run_id) IS NOT NEW.case_id "
        "BEGIN SELECT RAISE(ABORT, 'a finding belongs to its run''s case'); END",
        "CREATE TRIGGER cmx_job_same_case BEFORE INSERT ON processing_job WHEN NEW.document_id IS NOT NULL AND "
        "(SELECT case_id FROM documents_document WHERE id = NEW.document_id) IS NOT NEW.case_id BEGIN SELECT RAISE(ABORT, 'the job''s document belongs to another case'); END",
    ]
    return out


def _postgres(tables=None):
    out = ["""CREATE OR REPLACE FUNCTION cmx_write_once() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '%: % is not allowed (rows are write-once)', TG_TABLE_NAME, TG_OP USING ERRCODE = 'integrity_constraint_violation'; END $$"""]
    for table in WRITE_ONCE:
        if tables and table not in tables:
            continue
        out.append("CREATE TRIGGER cmx_%s_rows BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION cmx_write_once()" % (table, table))
        out.append("CREATE TRIGGER cmx_%s_truncate BEFORE TRUNCATE ON %s FOR EACH STATEMENT EXECUTE FUNCTION cmx_write_once()" % (table, table))
    changed = " OR ".join("NEW.%s IS DISTINCT FROM OLD.%s" % (c, c) for c in DOCUMENT_IDENTITY)
    out += [
        """CREATE OR REPLACE FUNCTION cmx_document_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'documents are not deleted by the application' USING ERRCODE = 'integrity_constraint_violation'; END IF;
  IF TG_OP = 'UPDATE' THEN
    IF %s OR (OLD.encounter_id IS NOT NULL AND NEW.encounter_id IS DISTINCT FROM OLD.encounter_id) THEN
      RAISE EXCEPTION 'a stored document keeps its identity' USING ERRCODE = 'integrity_constraint_violation'; END IF;
  END IF;
  IF NEW.encounter_id IS NOT NULL AND (SELECT case_id FROM cases_encounter WHERE id = NEW.encounter_id) IS DISTINCT FROM NEW.case_id THEN
    RAISE EXCEPTION 'the encounter belongs to another case' USING ERRCODE = 'integrity_constraint_violation'; END IF;
  RETURN NEW;
END $$""" % changed,
        "CREATE TRIGGER cmx_document_guard_rows BEFORE INSERT OR UPDATE OR DELETE ON documents_document FOR EACH ROW EXECUTE FUNCTION cmx_document_guard()",
        """CREATE OR REPLACE FUNCTION cmx_encounter_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN IF NEW.case_id IS DISTINCT FROM OLD.case_id THEN RAISE EXCEPTION 'an encounter stays in its case' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$""",
        "CREATE TRIGGER cmx_encounter_guard_rows BEFORE UPDATE ON cases_encounter FOR EACH ROW EXECUTE FUNCTION cmx_encounter_guard()",
        """CREATE OR REPLACE FUNCTION cmx_finding_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN IF (SELECT case_id FROM processing_analysisrun WHERE id = NEW.run_id) IS DISTINCT FROM NEW.case_id THEN
  RAISE EXCEPTION 'a finding belongs to its run''s case' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$""",
        "CREATE TRIGGER cmx_finding_guard_rows BEFORE INSERT ON processing_finding FOR EACH ROW EXECUTE FUNCTION cmx_finding_guard()",
        """CREATE OR REPLACE FUNCTION cmx_job_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN IF NEW.document_id IS NOT NULL AND (SELECT case_id FROM documents_document WHERE id = NEW.document_id) IS DISTINCT FROM NEW.case_id THEN
  RAISE EXCEPTION 'the job''s document belongs to another case' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$""",
        "CREATE TRIGGER cmx_job_guard_rows BEFORE INSERT ON processing_job FOR EACH ROW EXECUTE FUNCTION cmx_job_guard()",
    ]
    return out


def review_statements(vendor):
    """Append-only review decisions, and a decision belongs to the case of the run it was made against. Added after the original guards, with the table, by a later migration."""
    if vendor == "sqlite":
        out = ["CREATE TRIGGER cmx_%s_no_%s BEFORE %s ON %s BEGIN SELECT RAISE(ABORT, '%s'); END" % (REVIEW_TABLE, op.lower(), op, REVIEW_TABLE, REVIEW_MESSAGE) for op in ("UPDATE", "DELETE")]
        out.append("CREATE TRIGGER cmx_review_same_case BEFORE INSERT ON %s WHEN (SELECT case_id FROM processing_analysisrun WHERE id = NEW.run_id) IS NOT NEW.case_id "
                   "BEGIN SELECT RAISE(ABORT, 'a decision belongs to its run''s case'); END" % REVIEW_TABLE)
        return out
    if vendor == "postgresql":
        return ["CREATE TRIGGER cmx_%s_rows BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION cmx_write_once()" % (REVIEW_TABLE, REVIEW_TABLE),
                "CREATE TRIGGER cmx_%s_truncate BEFORE TRUNCATE ON %s FOR EACH STATEMENT EXECUTE FUNCTION cmx_write_once()" % (REVIEW_TABLE, REVIEW_TABLE),
                """CREATE OR REPLACE FUNCTION cmx_review_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN IF (SELECT case_id FROM processing_analysisrun WHERE id = NEW.run_id) IS DISTINCT FROM NEW.case_id THEN
  RAISE EXCEPTION 'a decision belongs to its run''s case' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$""",
                "CREATE TRIGGER cmx_review_guard_rows BEFORE INSERT ON %s FOR EACH ROW EXECUTE FUNCTION cmx_review_guard()" % REVIEW_TABLE]
    raise NotImplementedError(vendor)


def review_removal_statements(vendor):
    if vendor == "sqlite":
        return ["DROP TRIGGER IF EXISTS cmx_%s_no_update" % REVIEW_TABLE, "DROP TRIGGER IF EXISTS cmx_%s_no_delete" % REVIEW_TABLE, "DROP TRIGGER IF EXISTS cmx_review_same_case"]
    if vendor == "postgresql":
        return ["DROP TRIGGER IF EXISTS cmx_%s_rows ON %s" % (REVIEW_TABLE, REVIEW_TABLE), "DROP TRIGGER IF EXISTS cmx_%s_truncate ON %s" % (REVIEW_TABLE, REVIEW_TABLE),
                "DROP TRIGGER IF EXISTS cmx_review_guard_rows ON %s" % REVIEW_TABLE, "DROP FUNCTION IF EXISTS cmx_review_guard()"]
    raise NotImplementedError(vendor)


def install_review(schema_editor):
    for sql in review_statements(schema_editor.connection.vendor):
        schema_editor.execute(sql, params=None)


def remove_review(schema_editor):
    for sql in review_removal_statements(schema_editor.connection.vendor):
        schema_editor.execute(sql, params=None)


def install_statements(vendor, tables=None, review=False):
    if vendor == "postgresql":
        out = _postgres(tables)
    elif vendor == "sqlite":
        out = _sqlite(tables)
    else:
        raise NotImplementedError("database guards are defined for PostgreSQL and SQLite only, not %s" % vendor)
    return out + (review_statements(vendor) if review else [])


def remove_statements(vendor, review=False):
    """The review guards come off FIRST: their PostgreSQL triggers use cmx_write_once(), which the base removal drops (PostgreSQL refuses to drop a function that triggers still use)."""
    return (review_removal_statements(vendor) if review else []) + _remove_base(vendor)


def _remove_base(vendor):
    if vendor == "sqlite":
        return ["DROP TRIGGER IF EXISTS cmx_%s_no_%s" % (t, op) for t in WRITE_ONCE for op in ("update", "delete")] + [
            "DROP TRIGGER IF EXISTS %s" % n for n in ("cmx_document_identity", "cmx_document_no_delete", "cmx_encounter_case_fixed", "cmx_document_same_case_insert",
                                                     "cmx_document_same_case_update", "cmx_finding_same_case", "cmx_job_same_case")]
    if vendor == "postgresql":
        out = []
        for t in WRITE_ONCE:
            out += ["DROP TRIGGER IF EXISTS cmx_%s_rows ON %s" % (t, t), "DROP TRIGGER IF EXISTS cmx_%s_truncate ON %s" % (t, t)]
        out += ["DROP TRIGGER IF EXISTS cmx_document_guard_rows ON documents_document", "DROP TRIGGER IF EXISTS cmx_encounter_guard_rows ON cases_encounter",
                "DROP TRIGGER IF EXISTS cmx_finding_guard_rows ON processing_finding", "DROP TRIGGER IF EXISTS cmx_job_guard_rows ON processing_job",
                "DROP FUNCTION IF EXISTS cmx_write_once()", "DROP FUNCTION IF EXISTS cmx_document_guard()", "DROP FUNCTION IF EXISTS cmx_encounter_guard()",
                "DROP FUNCTION IF EXISTS cmx_finding_guard()", "DROP FUNCTION IF EXISTS cmx_job_guard()"]
        return out
    raise NotImplementedError(vendor)


def install(schema_editor, tables=None):
    for sql in install_statements(schema_editor.connection.vendor, tables):
        schema_editor.execute(sql, params=None)          # params=None: the SQL contains literal percent signs


def remove(schema_editor):
    for sql in remove_statements(schema_editor.connection.vendor):
        schema_editor.execute(sql, params=None)


class guards_suspended:
    """TEST AND MAINTENANCE USE ONLY: drop every guard for the duration of a block (inside the surrounding transaction, so a rolled-back test restores them) and install them
    again afterwards. Needs the table-owner privilege; the application's runtime role must not have it."""

    def __enter__(self):
        for sql in remove_statements(connection.vendor, review=True):
            with connection.cursor() as cur:
                cur.execute(sql)
        return self

    def __exit__(self, *exc):
        for sql in install_statements(connection.vendor, review=True):
            with connection.cursor() as cur:
                cur.execute(sql)
        return False
