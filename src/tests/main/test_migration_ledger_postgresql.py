"""Real PostgreSQL migration paths, isolated from pytest's migrated public schema."""

from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Requires PostgreSQL RLS"
)

BUSINESS_TABLES = (
    "auth_group_permissions",
    "auth_user_groups",
    "auth_user_user_permissions",
    "nurse_nurse_patients",
)


@pytest.fixture
def ledger_schema(django_db_setup, django_db_blocker):
    name = f"ledger_{uuid4().hex}"
    quote = connection.ops.quote_name
    with django_db_blocker.unblock():
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE ROLE {quote(name)} LOGIN NOSUPERUSER NOBYPASSRLS")
            cursor.execute(f"CREATE SCHEMA {quote(name)} AUTHORIZATION {quote(name)}")
            cursor.execute("SHOW search_path")
            original_search_path = cursor.fetchone()[0]
            cursor.execute(f"SET search_path TO {quote(name)}")
        try:
            yield name
        finally:
            # No role or schema changes escape into pytest-django's teardown.
            with connection.cursor() as cursor:
                cursor.execute("RESET ROLE")
                cursor.execute("SET default_transaction_read_only = off")
                cursor.execute(
                    "SELECT set_config('search_path', %s, false)",
                    [original_search_path],
                )
                cursor.execute(f"DROP SCHEMA {quote(name)} CASCADE")
                cursor.execute(f"DROP ROLE {quote(name)}")


def become_owner(name):
    with connection.cursor() as cursor:
        cursor.execute(f"SET ROLE {connection.ops.quote_name(name)}")
        cursor.execute(
            "SELECT current_user, rolsuper, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname = current_user"
        )
        assert cursor.fetchone() == (name, False, False, True)
        cursor.execute("SELECT current_schema()")
        assert cursor.fetchone() == (name,)


def ledger_rows():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, app, name, applied FROM django_migrations ORDER BY id"
        )
        return cursor.fetchall()


def protection_snapshot(tables):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
            "c.relacl::text, pg_get_userbyid(c.relowner) "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relname = ANY(%s) "
            "ORDER BY c.relname",
            [list(tables)],
        )
        relations = cursor.fetchall()
        cursor.execute(
            "SELECT c.relname, p.polname, p.polcmd, p.polpermissive, "
            "p.polroles, p.polqual::text, p.polwithcheck::text "
            "FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relname = ANY(%s) "
            "ORDER BY c.relname, p.polname",
            [list(tables)],
        )
        return relations, cursor.fetchall()


def migrate(**options):
    call_command(
        "migrate", interactive=False, verbosity=0, stdout=StringIO(), **options
    )


def assert_complete_and_stable():
    executor = MigrationExecutor(connection)
    assert executor.migration_plan(executor.loader.graph.leaf_nodes()) == []
    rows = ledger_rows()
    identities = [(row[1], row[2]) for row in rows]
    assert len(identities) == len(set(identities))
    assert set(executor.loader.disk_migrations) <= set(identities)
    assert ("main", "0002_row_level_security") in identities
    migrate(check_unapplied=True)
    migrate()
    assert ledger_rows() == rows
    ledger, _ = protection_snapshot(("django_migrations",))
    assert len(ledger) == 1
    assert ledger[0][1:3] == (True, False)


def assert_patient_read_policy(policies):
    assert len(policies) == 1
    assert policies[0][:4] == (
        "nurse_nurse_patients",
        "patient_association_owner_read",
        "r",
        True,
    )
    assert policies[0][-1] is None  # SELECT policy has no write condition.


def test_fresh_migrations_under_ordinary_owner(ledger_schema):
    become_owner(ledger_schema)
    assert connection.introspection.table_names() == []
    migrate()
    assert_complete_and_stable()
    relations, policies = protection_snapshot(BUSINESS_TABLES)
    assert len(relations) == len(BUSINESS_TABLES)
    assert all(row[1:3] == (True, True) for row in relations)
    assert_patient_read_policy(policies)
    MigrationExecutor(connection).migrate([("nurse", "0027_expiry_reminder_guards")])
    assert protection_snapshot(BUSINESS_TABLES) == (relations, [])
    migrate()
    assert protection_snapshot(BUSINESS_TABLES) == (relations, policies)


@pytest.fixture
def historical_ledger(ledger_schema):
    # Seed independently as admin: the original main.0002 cannot record its own
    # application under an ordinary owner. Never rely on the fresh test succeeding.
    MigrationExecutor(connection).migrate([("main", "0002_row_level_security")])
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE django_migrations ENABLE ROW LEVEL SECURITY")
        cursor.execute("ALTER TABLE django_migrations FORCE ROW LEVEL SECURITY")
        cursor.execute(
            "SELECT c.relname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relkind = 'r'"
        )
        for (table,) in cursor.fetchall():
            cursor.execute(
                f"ALTER TABLE {connection.ops.quote_name(table)} "
                f"OWNER TO {connection.ops.quote_name(ledger_schema)}"
            )
    rows = ledger_rows()
    assert ("main", "0002_row_level_security") in {(r[1], r[2]) for r in rows}
    business = protection_snapshot(BUSINESS_TABLES)
    assert len(business[0]) == len(BUSINESS_TABLES)
    assert all(row[1:3] == (True, True) for row in business[0])
    assert business[1] == []
    ledger = protection_snapshot(("django_migrations",))
    assert ledger[0][0][1:3] == (True, True)
    assert ledger[1] == []
    become_owner(ledger_schema)
    assert ledger_rows() == []  # Prove FORCE RLS actually hides the old history.
    return rows, business, ledger


def test_resume_historical_migrations_preserves_history_and_rls(historical_ledger):
    historical_rows, business, ledger = historical_ledger
    migrate()
    rows_by_id = {row[0]: row for row in ledger_rows()}
    assert [rows_by_id[row[0]] for row in historical_rows] == historical_rows
    migrated_relations, migrated_policies = protection_snapshot(BUSINESS_TABLES)
    assert migrated_relations == business[0]
    assert_patient_read_policy(migrated_policies)
    repaired, policies = protection_snapshot(("django_migrations",))
    assert repaired[0][1:3] == (True, False)
    assert repaired[0][3:] == ledger[0][0][3:]  # Preserve ACL and ownership.
    assert policies == ledger[1]
    assert_complete_and_stable()


@pytest.mark.parametrize("options", [{"check_unapplied": True}, {"plan": True}])
def test_historical_inspection_does_not_repair_ledger(historical_ledger, options):
    _, business, ledger = historical_ledger
    with connection.cursor() as cursor:
        cursor.execute("SET default_transaction_read_only = on")
    try:
        try:
            migrate(**options)
        except SystemExit as error:
            assert error.code == 1
        except CommandError:
            # A diagnostic asking for a normal migrate is allowed for an opaque
            # history; inspecting it must not perform a metadata repair.
            pass
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SET default_transaction_read_only = off")
    assert protection_snapshot(("django_migrations",)) == ledger
    assert protection_snapshot(BUSINESS_TABLES) == business
    assert ledger_rows() == []
