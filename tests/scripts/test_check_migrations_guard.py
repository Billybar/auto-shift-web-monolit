"""
The guard of scripts/check_migrations.py: it must refuse every database except its own throwaway one.
Also its trimming of Alembic's errors. Pure tests, no database. The script is loaded by path, since `scripts/` is not a package.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_migrations.py"
_spec = importlib.util.spec_from_file_location("check_migrations", _SCRIPT)
check_migrations = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = check_migrations  # its dataclasses look their module up while being built
_spec.loader.exec_module(check_migrations)

assert_throwaway_url = check_migrations.assert_throwaway_url
GuardRefused = check_migrations.GuardRefused


def test_accepts_its_own_throwaway_db():
    assert_throwaway_url(check_migrations.DB_URL, ["development", None])


def test_accepts_127_0_0_1():
    assert_throwaway_url("postgresql://u:p@127.0.0.1:5435/migcheck_db")


@pytest.mark.parametrize(
    "url, reason",
    [
        ("postgresql://u:p@localhost:5432/migcheck_db", "port 5432"),  # dev DB
        ("postgresql://u:p@localhost:5433/migcheck_db", "port 5433"),  # pytest DB
        ("postgresql://u:p@localhost:5434/migcheck_db", "port 5434"),  # e2e DB
        ("postgresql://u:p@localhost/migcheck_db", "port None"),  # default port is 5432
        ("postgresql://u:p@db:5435/migcheck_db", "host 'db'"),
        ("postgresql://u:p@203.0.113.7:5435/migcheck_db", "not local"),
        ("postgresql://u:p@localhost:5435/autoshift_db", "doesn't contain 'migcheck'"),
        ("postgresql://u:p@localhost:5435/", "doesn't contain 'migcheck'"),
        ("postgresql://u:p@localhost:notaport/migcheck_db", "invalid port"),
    ],
)
def test_refuses_other_databases(url, reason):
    with pytest.raises(GuardRefused, match=reason):
        assert_throwaway_url(url)


@pytest.mark.parametrize("environments", [["production"], [None, "production"], [" Production "]])
def test_refuses_when_environment_is_production(environments):
    with pytest.raises(GuardRefused, match="production"):
        assert_throwaway_url(check_migrations.DB_URL, environments)


def test_main_refuses_before_touching_docker(monkeypatch, capsys):
    """A wrong URL stops main() before it starts a container or imports app settings."""
    monkeypatch.setattr(check_migrations, "DB_URL", "postgresql://u:p@localhost:5432/migcheck_db")
    monkeypatch.setattr(check_migrations, "_environment_values", lambda: ["development"])

    def fail(*args, **kwargs):
        raise AssertionError("docker compose must not run")

    monkeypatch.setattr(check_migrations, "_compose", fail)
    monkeypatch.setattr(check_migrations.subprocess, "run", fail)

    assert check_migrations.main([]) == 1
    assert "Refusing to run: port 5432" in capsys.readouterr().err


def test_alembic_error_keeps_the_exception_without_the_traceback():
    output = (
        "INFO  [alembic.runtime.migration] Running upgrade a -> b, add x\n"
        "Traceback (most recent call last):\n"
        '  File "ops.py", line 10, in add_column\n'
        "    return operations.invoke(op)\n"
        "           ^^^^^^^^^^^^^^^^^^^^^\n"
        '  File "base.py", line 20, in execute\n'
        "    cursor.execute(statement, parameters)\n"
        'sqlalchemy.exc.IntegrityError: (psycopg2.errors.NotNullViolation) column "x" contains null values\n'
        "\n"
        "[SQL: ALTER TABLE users ADD COLUMN x INTEGER NOT NULL]\n"
    )
    assert check_migrations.alembic_error(output) == (
        'sqlalchemy.exc.IntegrityError: (psycopg2.errors.NotNullViolation) column "x" contains null values\n'
        "\n"
        "[SQL: ALTER TABLE users ADD COLUMN x INTEGER NOT NULL]"
    )


def test_alembic_error_without_a_traceback_keeps_the_output():
    assert check_migrations.alembic_error("FAILED: Can't locate revision identified by 'zz'") == (
        "FAILED: Can't locate revision identified by 'zz'"
    )
