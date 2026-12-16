"""Provision identities and apply the existing SQL baseline exactly once."""
import hashlib
import os
import re
from pathlib import Path

import psycopg
from psycopg import sql

SCHEMAS = ("auth", "hotel", "booking", "review", "ai")
OWNER = sql.Identifier("hg_owner")
SQL_DIR = Path(__file__).with_name("sql")
LOCK_KEY = 108033649
MIGRATIONS = (
    "001_initial.sql", "003_booking_creation_response.sql",
    "004_booking_event_audit.sql", "005_booking_stream_retry.sql",
    "006_moderation_stream_retry.sql", "007_review_booking.sql",
)


def run_sql(connection, name):
    # The source SQL is also runnable directly with psql. The runner owns the transaction.
    source = (SQL_DIR / name).read_text(encoding="utf-8")
    match = re.fullmatch(r"(?:--[^\n]*\n)*\s*BEGIN;\s*(.*?)\s*COMMIT;\s*", source, re.S)
    if not match:
        raise ValueError(f"Expected BEGIN/COMMIT wrappers in {name}")
    connection.execute(match.group(1))


def provision(connection, database_name, passwords):
    if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname = 'hg_owner'").fetchone():
        connection.execute("CREATE ROLE hg_owner NOLOGIN")
    database = sql.Identifier(database_name)
    connection.execute(sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(database))
    connection.execute(sql.SQL("GRANT CONNECT, CREATE ON DATABASE {} TO {}").format(database, OWNER))
    connection.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    for schema, password in passwords.items():
        username = f"hg_{schema}"
        role = sql.Identifier(username)
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (username,)).fetchone():
            connection.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
        connection.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password)))
        connection.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, role))
        connection.execute(sql.SQL("ALTER ROLE {} IN DATABASE {} SET search_path TO pg_catalog, {}").format(
            role, database, sql.Identifier(schema)))


def apply_migration(connection, filename):
    digest = hashlib.sha256((SQL_DIR / filename).read_text(encoding="utf-8").encode()).hexdigest()
    applied = connection.execute(
        "SELECT sha256 FROM migration_meta.versions WHERE version = %s", (filename,)
    ).fetchone()
    if applied:
        if applied[0] != digest:
            raise RuntimeError("Applied migration checksum differs from the source")
        return "already applied"
    run_sql(connection, filename)
    connection.execute("INSERT INTO migration_meta.versions(version, sha256) VALUES (%s, %s)",
                       (filename, digest))
    return "applied"


def migrate(connection):
    connection.execute("SET LOCAL ROLE hg_owner")
    connection.execute("CREATE SCHEMA IF NOT EXISTS migration_meta")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS migration_meta.versions (
            version text PRIMARY KEY,
            sha256 text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    return {filename: apply_migration(connection, filename) for filename in MIGRATIONS}


def grant(connection, schema):
    namespace = sql.Identifier(schema)
    role = sql.Identifier(f"hg_{schema}")
    connection.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(namespace))
    connection.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(namespace, role))
    connection.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
        namespace, role))
    connection.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} "
                               "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}").format(namespace, role))


def main():
    database = os.environ["DB_NAME"]
    passwords = {schema: os.environ[f"{schema.upper()}_DB_PASSWORD"] for schema in SCHEMAS}
    if not all(passwords.values()):
        raise ValueError("Every service database password must be set")
    with psycopg.connect(host=os.environ["DB_HOST"], dbname=database, user="postgres",
                         password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
        provision(connection, database, passwords)
        versions = migrate(connection)
        for schema in SCHEMAS:
            grant(connection, schema)
        seed = os.getenv("DEMO_SEED", "0") == "1"
        if seed:
            run_sql(connection, "002_demo_seed.sql")
            hotels = connection.execute("SELECT count(*) FROM hotel.hotels").fetchone()[0]
            rooms = connection.execute("SELECT count(*) FROM hotel.rooms").fetchone()[0]
    for filename, status in versions.items():
        print(f"{filename}: {status}")
    if seed:
        print(f"002_demo_seed.sql: executed; catalog totals hotels={hotels}, rooms={rooms}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Connection errors and SQL statements can contain configuration values.
        raise SystemExit(f"Migration failed ({type(error).__name__}, SQLSTATE={getattr(error, 'sqlstate', None)})") from None
