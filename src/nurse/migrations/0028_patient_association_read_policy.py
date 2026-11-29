from django.db import migrations


def create_read_policy(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute("SET LOCAL lock_timeout = '2s'")
    schema_editor.execute(
        """
        CREATE POLICY patient_association_owner_read ON nurse_nurse_patients
        FOR SELECT USING (
            EXISTS (
                SELECT 1 FROM nurse_nurse AS nurse
                WHERE nurse.id = nurse_nurse_patients.nurse_id
                  AND nurse.user_id::text =
                      current_setting('ordopro.patient_user_id', true)
            )
        )
        """
    )


def drop_read_policy(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute("SET LOCAL lock_timeout = '2s'")
    schema_editor.execute(
        "DROP POLICY patient_association_owner_read ON nurse_nurse_patients"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("main", "0002_row_level_security"),
        ("nurse", "0027_expiry_reminder_guards"),
    ]

    operations = [migrations.RunPython(create_read_policy, drop_read_policy)]
