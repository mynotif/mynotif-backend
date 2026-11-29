"""Restore owner access to the historical migration ledger before loading it."""

from django.core.management.base import CommandError
from django.core.management.commands.migrate import Command as DjangoMigrateCommand
from django.db import OperationalError, connections, transaction
from django.db.migrations.recorder import MigrationRecorder


def blocked_ledger(cursor, table_name):
    # to_regclass follows the same search_path as the recorder's unqualified SQL.
    cursor.execute(
        """
        SELECT c.oid,
               pg_catalog.quote_ident(n.nspname) || '.' ||
               pg_catalog.quote_ident(c.relname)
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE c.oid = pg_catalog.to_regclass(%s)
          AND c.relkind IN ('r', 'p')
          AND c.relrowsecurity AND c.relforcerowsecurity
          AND pg_catalog.pg_has_role(c.relowner, 'USAGE')
          AND pg_catalog.row_security_active(c.oid)
          AND NOT EXISTS (
              SELECT 1 FROM pg_catalog.pg_policy p WHERE p.polrelid = c.oid
          )
        """,
        [table_name],
    )
    return cursor.fetchone()


def ensure_ledger_access(connection, inspect_only=False):
    quote = connection.ops.quote_name
    table_name = quote(MigrationRecorder.Migration._meta.db_table)
    with connection.cursor() as cursor:
        candidate = blocked_ledger(cursor, table_name)
    if candidate is None:
        return
    if inspect_only:
        raise CommandError(
            "The historical migration ledger is hidden by row-level security; "
            "run migrate without --check or --plan to restore owner access first."
        )
    _, relation = candidate
    try:
        # Commit the repair before Django loads or applies any migrations. A later
        # migration failure must leave the existing history accessible for retry.
        with transaction.atomic(using=connection.alias):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"LOCK TABLE ONLY {relation} IN ACCESS EXCLUSIVE MODE NOWAIT"
                )
                # Flags, policies or ownership may have changed before the lock.
                if blocked_ledger(cursor, table_name) == candidate:
                    cursor.execute(
                        f"ALTER TABLE ONLY {relation} NO FORCE ROW LEVEL SECURITY"
                    )
    except OperationalError as error:
        if getattr(error.__cause__, "pgcode", None) != "55P03":
            raise
        raise CommandError(
            "The migration ledger is busy; retry migrate after the competing "
            "transaction completes."
        ) from error


class Command(DjangoMigrateCommand):
    def handle(self, *args, **options):
        connection = connections[options["database"]]
        if connection.vendor == "postgresql":
            ensure_ledger_access(
                connection,
                inspect_only=options["check_unapplied"] or options["plan"],
            )
        return super().handle(*args, **options)
