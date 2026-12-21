"""
Checks the Alembic migrations against a copy of the production schema, before a deploy.

The tests build their tables with create_all and never run Alembic, so a migration can pass every
test and still fail on production (drift, an old revision, existing rows that break a NOT NULL).
This script:
  1. starts a throwaway Postgres (docker-compose.migration-check-db.yml, 127.0.0.1:5435),
  2. restores a schema-only dump of production into it (default migration-check/prod-schema.sql),
  3. adds one synthetic row to each table, so a migration meets existing rows,
  4. runs `alembic upgrade head`, `alembic downgrade <production's revision>`, `alembic upgrade head`,
  5. reports the differences left between the migrated schema and models.py,
  6. stops the throwaway Postgres (unless --keep).

It only ever connects to its own throwaway DB: the URL is a constant here, checked by
assert_throwaway_url before anything runs, and set in the environment before `app` is imported,
so .env's DATABASE_URL never applies (load_dotenv doesn't override a variable that is already set).

Usage (from the repo root, with the repo's .venv):
    python scripts/check_migrations.py [--dump PATH] [--strict] [--keep]

Exit codes: 0 the migrations worked, 1 a step failed or the guard refused, 2 drift found with --strict.
How to take the dump: see "Commands" in CLAUDE.md. One synthetic row per table can't stand in for real
data, so a migration that changes existing data still needs a review by hand.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Nothing from `app` is imported at module level: app.core.config reads DATABASE_URL on import,
# so it may only be imported after main() has put the throwaway URL in the environment.

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "docker-compose.migration-check-db.yml"
DEFAULT_DUMP = REPO_ROOT / "migration-check" / "prod-schema.sql"

SERVICE = "db_migcheck"
DB_USER = "migcheck_user"
DB_NAME = "migcheck_db"
DB_URL = f"postgresql://{DB_USER}:migcheck_pass@localhost:5435/{DB_NAME}"

ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1"})
ALLOWED_PORT = 5435
REQUIRED_NAME_PART = "migcheck"

# config.py refuses to start without one. Nothing here signs a token.
_PLACEHOLDER_SECRET = "migration-check-placeholder-not-a-secret"


class CheckFailed(Exception):
    """A step failed; the message says which and why."""


class GuardRefused(CheckFailed):
    """The target database is not this script's throwaway one."""


def assert_throwaway_url(url: str, environments: Iterable[str | None] = ()) -> None:
    """
    Refuses (GuardRefused) unless `url` is this script's throwaway DB: host localhost or 127.0.0.1,
    port 5435, a database name containing "migcheck", and none of `environments` is "production".
    """
    for environment in environments:
        if (environment or "").strip().lower() == "production":
            raise GuardRefused("ENVIRONMENT is production: the migration check runs on a development machine only")

    parts = urlsplit(url)
    if parts.hostname not in ALLOWED_HOSTS:
        raise GuardRefused(f"host {parts.hostname!r} is not local (allowed: {', '.join(sorted(ALLOWED_HOSTS))})")
    try:
        port = parts.port
    except ValueError as exc:
        raise GuardRefused(f"invalid port in the database URL: {exc}") from exc
    if port != ALLOWED_PORT:
        raise GuardRefused(f"port {port} is not the migration-check port {ALLOWED_PORT}")
    db_name = parts.path.lstrip("/")
    if REQUIRED_NAME_PART not in db_name:
        raise GuardRefused(f"database name {db_name!r} doesn't contain {REQUIRED_NAME_PART!r}")


def _environment_values() -> list[str | None]:
    """ENVIRONMENT from the process and from .env: either one saying production stops the check."""
    from dotenv import dotenv_values

    env_file = REPO_ROOT / ".env"
    from_file = dotenv_values(env_file).get("ENVIRONMENT") if env_file.exists() else None
    return [os.environ.get("ENVIRONMENT"), from_file]


# --- Docker ----------------------------------------------------------------------------------------


def _compose(*args: str, stdin: Any = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), *args],
        cwd=REPO_ROOT,
        stdin=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _psql_args(*extra: str) -> list[str]:
    return ["exec", "-T", SERVICE, "psql", "-U", DB_USER, "-d", DB_NAME, "-v", "ON_ERROR_STOP=1", "-q", *extra]


def _tail(text: str, lines: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def start_db() -> None:
    """Starts the throwaway Postgres and empties its public schema (a --keep run may have left data)."""
    result = _compose("up", "-d", "--wait")
    if result.returncode != 0:
        raise CheckFailed(f"could not start the throwaway Postgres (is Docker running?):\n{_tail(result.stderr)}")
    result = _compose(*_psql_args("-c", "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"))
    if result.returncode != 0:
        raise CheckFailed(f"could not empty the throwaway DB:\n{_tail(result.stderr)}")


def stop_db() -> None:
    """Stops and removes the throwaway Postgres; its data lives on tmpfs and is gone with it."""
    result = _compose("down")
    if result.returncode != 0:
        print(f"!! could not stop the throwaway Postgres:\n{_tail(result.stderr)}", file=sys.stderr)


def restore_dump(dump: Path) -> None:
    """Pipes the dump to psql inside the container; any SQL error stops the restore."""
    with dump.open("rb") as handle:
        result = subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), *_psql_args()],
            cwd=REPO_ROOT,
            stdin=handle,
            capture_output=True,
        )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        hint = ""
        if "restrict" in stderr:
            hint = "\nThe dump came from a newer pg_dump than the local psql: run `docker pull postgres:15`."
        raise CheckFailed(f"restoring {dump} failed:\n{_tail(stderr)}{hint}")


# --- Synthetic rows --------------------------------------------------------------------------------


class _NoValue(Exception):
    """No synthetic value for this column type."""


def _value_for(column: Any) -> Any:
    """A fixed value of the column's type that passes the schema's usual checks (lowercase, small, in range)."""
    import sqlalchemy as sa
    from sqlalchemy.dialects import postgresql

    col_type = column.type
    if isinstance(col_type, sa.Enum):
        if not col_type.enums:
            raise _NoValue(f"enum {col_type.name} has no values")
        return col_type.enums[0]
    if isinstance(col_type, (sa.JSON, postgresql.JSON, postgresql.JSONB)):
        return {}
    if isinstance(col_type, postgresql.ARRAY):
        return []
    if isinstance(col_type, sa.Uuid):
        return uuid.UUID(int=1)
    if isinstance(col_type, sa.Boolean):
        return False
    if isinstance(col_type, sa.DateTime):
        return datetime(2026, 1, 4, 8, 0, tzinfo=timezone.utc if col_type.timezone else None)
    if isinstance(col_type, sa.Date):
        return date(2026, 1, 4)
    if isinstance(col_type, sa.Time):
        return time(8, 0)
    if isinstance(col_type, sa.Interval):
        return timedelta(hours=1)
    if isinstance(col_type, (sa.Integer, sa.Numeric, sa.Float)):
        return 1
    if isinstance(col_type, sa.LargeBinary):
        return b"x"
    if isinstance(col_type, sa.String):
        return "x"
    raise _NoValue(f"no synthetic value for type {col_type!r} of column {column.name}")


def _fills_itself(column: Any) -> bool:
    """True when Postgres fills the column: a default, a sequence, an identity or a computed column."""
    return column.server_default is not None or column.identity is not None or column.computed is not None


@dataclass
class SeedReport:
    filled: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)


def seed_rows(url: str) -> SeedReport:
    """
    Inserts one row into each table of the restored schema, parents first (best effort).

    The schema is reflected from the DB, so the rows fit production's columns, not models.py.
    Required columns get a fixed value by type, foreign keys the parent's row, and other nullable
    columns stay NULL, as they often are on production. A table whose insert fails (a check
    constraint, a parent without a row) is rolled back to its savepoint and reported as skipped.
    """
    import sqlalchemy as sa

    report = SeedReport()
    engine = sa.create_engine(url)
    try:
        metadata = sa.MetaData()
        metadata.reflect(bind=engine)
        rows: dict[str, dict[str, Any]] = {}
        with engine.connect() as conn, conn.begin():
            for table in metadata.sorted_tables:
                if table.name == "alembic_version":
                    continue
                try:
                    values = _row_values(table, rows)
                except _NoValue as exc:
                    report.skipped[table.name] = str(exc)
                    continue
                savepoint = conn.begin_nested()
                try:
                    row = conn.execute(table.insert().values(values).returning(*table.c)).mappings().one()
                except sa.exc.DBAPIError as exc:
                    savepoint.rollback()
                    report.skipped[table.name] = str(exc.orig).strip().splitlines()[0]
                    continue
                savepoint.commit()
                rows[table.name] = dict(row)
                report.filled.append(table.name)
    finally:
        engine.dispose()
    return report


def _row_values(table: Any, rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for column in table.columns:
        foreign_key = next(iter(column.foreign_keys), None)
        if foreign_key is not None:
            parent = rows.get(foreign_key.column.table.name)
            if parent is not None:
                values[column.name] = parent[foreign_key.column.name]
                continue
            if not column.nullable and not _fills_itself(column):
                raise _NoValue(f"parent table {foreign_key.column.table.name} has no row")
            continue
        if column.nullable or _fills_itself(column):
            continue
        values[column.name] = _value_for(column)
    return values


# --- Alembic ---------------------------------------------------------------------------------------


def _script_directory() -> Any:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(REPO_ROOT / "alembic.ini")))


def read_revision(url: str) -> str:
    """Production's revision, from the alembic_version row the dump carries."""
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            if not sa.inspect(conn).has_table("alembic_version"):
                raise CheckFailed("the dump has no alembic_version table: is it a dump of the app's database?")
            revisions = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all()
    finally:
        engine.dispose()
    if not revisions:
        raise CheckFailed(
            "alembic_version is empty: the dump was taken without its data. Append it with the second "
            "pg_dump command in CLAUDE.md (--data-only -t alembic_version)."
        )
    if len(revisions) > 1:
        raise CheckFailed(f"alembic_version has several rows ({', '.join(revisions)}); expected one head")
    return revisions[0]


def alembic_error(output: str) -> str:
    """The exception at the end of Alembic's output, without the traceback frames above it."""
    lines = output.strip().splitlines()
    frames = [i for i, line in enumerate(lines) if line.lstrip().startswith('File "')]
    if not frames:
        return _tail(output)
    error = lines[frames[-1] + 1:]
    while error and error[0].startswith("    "):  # the last frame's source line and its ^^^ marker
        error.pop(0)
    return "\n".join(error) or _tail(output)


def run_alembic(*args: str) -> None:
    """Runs `python -m alembic <args>` against the throwaway DB and prints the migrations it ran."""
    label = "alembic " + " ".join(args)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=REPO_ROOT,
        env=os.environ.copy(),  # main() set DATABASE_URL to the throwaway DB
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    ran = [line.split("Running ", 1)[1] for line in result.stderr.splitlines() if "Running " in line]
    if result.returncode != 0:
        failed_in = f"in: {ran[-1]}\n" if ran else ""
        raise CheckFailed(f"`{label}` failed {failed_in}{alembic_error(result.stdout + result.stderr)}")
    print(f"== {label}: OK")
    for step in ran:
        print(f"   {step}")


# --- Drift -----------------------------------------------------------------------------------------


def _name_of(obj: Any) -> str:
    name = getattr(obj, "name", None)
    if name:
        return name
    columns = getattr(obj, "columns", None)
    return "(" + ", ".join(c.name for c in columns) + ")" if columns is not None else repr(obj)


def describe_diff(diff: Any) -> str:
    """One line for an entry of alembic's compare_metadata."""
    if isinstance(diff, list):  # the modify_* changes of one column come as a list
        return "; ".join(describe_diff(item) for item in diff)
    op = diff[0]
    if op in ("add_table", "remove_table"):
        return f"{op} {diff[1].name}"
    if op in ("add_column", "remove_column"):
        return f"{op} {diff[2]}.{diff[3].name}"
    if op in ("add_index", "remove_index", "add_constraint", "remove_constraint", "add_fk", "remove_fk"):
        obj = diff[1]
        table = getattr(obj, "table", None)
        return f"{op} {_name_of(obj)} on {table.name if table is not None else '?'}"
    if op.startswith("modify_") and len(diff) >= 7:
        _, _schema, table_name, column_name, _info, old, new = diff[:7]
        return f"{op} {table_name}.{column_name}: {old!r} -> {new!r}"
    return repr(diff)


def schema_drift(url: str) -> list[str]:
    """The differences between the DB's schema and models.py, as autogenerate would see them."""
    import sqlalchemy as sa
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    import app.core.models  # noqa: F401  registers every table on Base.metadata
    from app.core.database import Base

    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            return [describe_diff(diff) for diff in compare_metadata(context, Base.metadata)]
    finally:
        engine.dispose()


# --- Main ------------------------------------------------------------------------------------------


def _print_list(title: str, items: list[str]) -> None:
    print(f"== {title} ({len(items)})" + (":" if items else ""))
    for item in items:
        print(f"   - {item}")


def run_check(dump: Path, strict: bool) -> int:
    """Steps 2-5 of the module docstring, on a running throwaway DB. Returns the exit code."""
    restore_dump(dump)
    production_revision = read_revision(DB_URL)
    script = _script_directory()
    head = script.get_current_head()
    try:
        script.get_revision(production_revision)
    except Exception as exc:  # alembic raises several types for an unknown revision
        raise CheckFailed(
            f"production is at revision {production_revision}, which this branch doesn't know ({exc})"
        ) from exc
    print(f"== Production schema restored: revision {production_revision}, head {head}")

    seeded = seed_rows(DB_URL)
    print(f"== Synthetic rows: {len(seeded.filled)} tables filled, {len(seeded.skipped)} left empty")
    for table_name, reason in seeded.skipped.items():
        print(f"   - {table_name} empty: {reason}")

    run_alembic("upgrade", "head")
    drift = schema_drift(DB_URL)

    round_trip_drift: list[str] = []
    if production_revision == head:
        print("== Production is already at head: no migration to deploy, downgrade skipped")
    else:
        run_alembic("downgrade", production_revision)
        run_alembic("upgrade", "head")
        round_trip_drift = [item for item in schema_drift(DB_URL) if item not in drift]

    _print_list("Drift between the migrated schema and models.py", drift)
    if round_trip_drift:
        _print_list("New after the downgrade and upgrade again (the downgrade doesn't undo the upgrade)",
                    round_trip_drift)

    if strict and (drift or round_trip_drift):
        print("RESULT: migrations OK, but drift found (--strict)")
        return 2
    print("RESULT: migrations OK" + (" (drift reported above; --strict fails on it)" if drift or round_trip_drift else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Runs the check; see the module docstring."""
    parser = argparse.ArgumentParser(description="Check the Alembic migrations against a copy of the production schema.")
    parser.add_argument("--dump", type=Path, default=DEFAULT_DUMP, help=f"schema dump to restore (default {DEFAULT_DUMP.relative_to(REPO_ROOT)})")
    parser.add_argument("--strict", action="store_true", help="exit 2 when the migrated schema differs from models.py")
    parser.add_argument("--keep", action="store_true", help="leave the throwaway Postgres running (psql on 127.0.0.1:5435)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace", line_buffering=True)  # keeps it in order with stderr

    try:
        assert_throwaway_url(DB_URL, _environment_values())
    except GuardRefused as exc:
        print(f"Refusing to run: {exc}", file=sys.stderr)
        return 1
    # Before anything imports app.core.config: load_dotenv() never overrides these, so .env can't win
    os.environ["DATABASE_URL"] = DB_URL
    os.environ.setdefault("SECRET_KEY", _PLACEHOLDER_SECRET)

    dump: Path = args.dump.resolve()
    if not dump.is_file():
        print(f"No dump at {dump}. Take one on the server (see 'Commands' in CLAUDE.md) or pass --dump.", file=sys.stderr)
        return 1

    try:
        start_db()
        return run_check(dump, args.strict)
    except CheckFailed as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        if args.keep:
            print(f"== Kept the throwaway Postgres: {DB_URL} (stop it with docker compose -f {COMPOSE_FILE.name} down)")
        else:
            stop_db()


if __name__ == "__main__":
    sys.exit(main())
