"""The engine for a database URL: SQLite by default, Postgres by changing only the URL."""

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, make_url


def make_engine(url: str) -> Engine:
    """An engine for `url`. It connects on first use, and closes its connections when disposed of.

    A bare `postgresql://` URL uses psycopg 3, the driver the project
    installs. A SQLite file's directory is created when missing.
    """
    parsed = make_url(url)
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")
    if parsed.get_backend_name() != "sqlite":
        return create_engine(parsed)

    if parsed.database not in (None, "", ":memory:"):
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(parsed)
    event.listen(engine, "connect", _enforce_foreign_keys)
    return engine


def _enforce_foreign_keys(dbapi_connection: Any, _: Any) -> None:
    """SQLite ignores foreign keys, and so the case results' cascade, unless each connection turns them on."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()
