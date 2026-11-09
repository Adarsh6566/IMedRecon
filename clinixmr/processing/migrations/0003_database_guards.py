from django.db import migrations

from clinixmr import dbguards


def forward(apps, schema_editor):
    dbguards.install(schema_editor)


def backward(apps, schema_editor):
    dbguards.remove(schema_editor)


class Migration(migrations.Migration):
    """Immutability and same-case integrity enforced by the database itself. NOTE for later migrations: on SQLite, altering one of the guarded tables rebuilds it and drops its
    triggers; such a migration must call `dbguards.install` again (a test asserts that every guard exists after all migrations have run)."""

    dependencies = [
        ("processing", "0002_job_retry_of"),
        ("documents", "0002_remove_document_document_state_valid_and_more"),
        ("cases", "0002_encounter"),
        ("audit", "0001_initial"),
    ]
    operations = [migrations.RunPython(forward, backward)]
