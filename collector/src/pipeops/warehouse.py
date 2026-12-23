"""Ask the warehouse, reading only. The one place where PipeOPS looks at data and not at metadata."""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from typing import Any

Ask = Callable[[str], list[tuple[Any, ...]]]

SECONDS = 60


class CannotAsk(Exception):
    """The warehouse refused a query or took too long. Its message can quote data, so keep it out of files."""


@contextmanager
def connect(url: str, seconds: int = SECONDS) -> Iterator[Ask]:
    """`postgresql://user@host/database`, with the password in PGPASSWORD or ~/.pgpass."""
    if not url.startswith(("postgres://", "postgresql://")):
        raise CannotAsk("only Postgres can be asked so far: postgresql://user@host/database")
    try:
        import psycopg
    except ImportError as error:
        raise CannotAsk("this needs psycopg: uv sync --extra postgres") from error
    try:
        connection = psycopg.connect(url, options=f"-c statement_timeout={seconds}s -c timezone=UTC")
    except psycopg.Error as error:
        raise CannotAsk(str(error)) from error
    connection.read_only = True
    connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ  # Every step sees the same moment.

    def ask(sql: str) -> list[tuple[Any, ...]]:
        try:
            with connection.transaction():
                return connection.execute(sql).fetchall()
        except psycopg.Error as error:
            raise CannotAsk(str(error)) from error

    with closing(connection):
        connection.execute("select 1")  # Opens the transaction the steps share.
        yield ask
