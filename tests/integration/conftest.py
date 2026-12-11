"""Run history's databases: a SQLite file in a temp directory, and Postgres in a container."""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from docker.errors import DockerException
from sqlalchemy import create_engine, make_url, text
from testcontainers.community.postgres import PostgresContainer

POSTGRES_IMAGE = "postgres:17-alpine"


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[str]:
    """The URL of a Postgres server shared by the session's tests.

    Without Docker the Postgres tests are skipped locally, and fail in CI,
    where they must always run.
    """
    try:
        # Both reach Docker: the constructor for its client, start() for the container
        container = PostgresContainer(POSTGRES_IMAGE, driver="psycopg").start()
    except DockerException as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Postgres needs Docker, which is not available: {error}")
    try:
        yield container.get_connection_url()
    finally:
        container.stop()


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    """The URL of an empty database, created for one test."""
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path / 'history.db'}"
        return

    server = request.getfixturevalue("postgres_server")
    name = f"test_{uuid.uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        yield make_url(server).set(database=name).render_as_string(hide_password=False)
        # No FORCE: a connection the test left open makes the drop fail, and the test with it
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
    finally:
        admin.dispose()
