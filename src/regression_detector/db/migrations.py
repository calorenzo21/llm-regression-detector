"""Applies the Alembic migrations, which live outside the package, in `migrations/` at the repo root."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Connection, Engine, inspect

MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"
# The revision that creates the tables the CLI created on every connect before migrations existed
INITIAL_REVISION = "0001"


def latest_revision() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    if head is None:
        raise RuntimeError(f"No migrations in {MIGRATIONS}")
    return head


def is_known(revision: str) -> bool:
    """Whether `revision` is one of the migrations; one that isn't came from a newer version of the code."""
    try:
        return ScriptDirectory.from_config(_config()).get_revision(revision) is not None
    except CommandError:
        # Raised for a revision that none of the migrations has
        return False


def current_revision(engine: Engine) -> str | None:
    """The revision the database is at, or None when no migration was ever applied to it."""
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def upgrade(engine: Engine) -> str:
    """Apply the migrations the database is missing, in one transaction, and return the latest revision.

    A database created before migrations existed already holds the initial
    revision's tables, so it is marked as being at that revision first.
    """
    with engine.begin() as connection:
        config = _config(connection)
        if _predates_migrations(connection):
            command.stamp(config, INITIAL_REVISION)
        command.upgrade(config, "head")
    return latest_revision()


def _predates_migrations(connection: Connection) -> bool:
    tables = set(inspect(connection).get_table_names())
    return "runs" in tables and "alembic_version" not in tables


def _config(connection: Connection | None = None) -> Config:
    """Alembic's configuration, built here instead of read from alembic.ini. `migrations/env.py` uses `connection`."""
    config = Config()
    # Options go through ConfigParser's interpolation, which treats % as special
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    config.attributes["connection"] = connection
    return config
