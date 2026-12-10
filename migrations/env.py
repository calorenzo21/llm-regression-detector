"""Alembic's entry point: applies the revisions in versions/ to Run history's database.

`regression-detector db upgrade` hands it an open connection. The alembic
command line, used to write new revisions, connects to DB__URL instead.
"""

from alembic import context
from sqlalchemy import Connection

from regression_detector.config import get_settings
from regression_detector.db.engine import make_engine
from regression_detector.db.tables import Base


def run_migrations(connection: Connection) -> None:
    # Batch mode rebuilds a table to alter it, the only way SQLite can
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run_migrations(connection)
else:
    engine = make_engine(get_settings().db.url)
    try:
        with engine.connect() as connection:
            run_migrations(connection)
    finally:
        engine.dispose()
