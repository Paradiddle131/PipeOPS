"""Ask the warehouse, reading only. The one place where PipeOPS looks at data and not at metadata."""

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from typing import Any
from urllib.parse import parse_qs, urlsplit

Ask = Callable[[str], list[tuple[Any, ...]]]

SECONDS = 60
GIB = 2**30
OURS = "/* pipeops */ "  # Tells our queries from those of readers in the warehouse's own log.


class CannotAsk(Exception):
    """The warehouse refused a query or took too long. Its message can quote data, so keep it out of files."""


class TooDear(CannotAsk):
    """It would bill more than allowed, so it was not run."""


class NeverAnswers(CannotAsk):
    """Not before something is changed here."""


def connect(url: str, seconds: int = SECONDS) -> AbstractContextManager[Ask]:
    """`postgresql://user@host/database`, or `bigquery://project` with the project that pays."""
    if url.startswith(("postgres://", "postgresql://")):
        return _postgres(url, seconds)
    if url.startswith("bigquery://"):
        return _bigquery(url, seconds)
    raise NeverAnswers("only these can be asked: postgresql://user@host/database and bigquery://project")


@contextmanager
def _postgres(url: str, seconds: int) -> Iterator[Ask]:
    """The password comes from PGPASSWORD or ~/.pgpass."""
    try:
        import psycopg
    except ImportError as error:
        raise NeverAnswers("this needs psycopg: uv sync --extra postgres") from error
    try:
        connection = psycopg.connect(url, options=f"-c statement_timeout={seconds}s -c timezone=UTC")
    except psycopg.Error as error:
        raise CannotAsk(str(error)) from error
    connection.read_only = True
    connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ  # Every step sees the same moment.

    def ask(sql: str) -> list[tuple[Any, ...]]:
        try:
            with connection.transaction():
                return connection.execute(OURS + sql).fetchall()
        except psycopg.Error as error:
            raise CannotAsk(str(error)) from error

    with closing(connection):
        connection.execute("select 1")  # Opens the transaction the steps share.
        yield ask


@contextmanager
def _bigquery(url: str, seconds: int) -> Iterator[Ask]:
    """One connection may bill 1 GiB, or `?gib=` something else.

    BigQuery itself refuses the query that would go over it, and does not bill that one.
    """
    try:
        left = int(float(parse_qs(urlsplit(url).query).get("gib", ["1"])[0]) * GIB)
    except ValueError as error:
        raise NeverAnswers("give the limit as a number: bigquery://project?gib=5") from error
    with bigquery_client(url) as client:
        from google.cloud import bigquery

        retry = bigquery.DEFAULT_RETRY.with_timeout(seconds)

        def ask(sql: str) -> list[tuple[Any, ...]]:
            nonlocal left
            limits = {"maximum_bytes_billed": max(left, 1), "job_timeout_ms": seconds * 1000}
            config = bigquery.QueryJobConfig(**limits)
            with refusals():
                job = client.query(
                    OURS + sql, job_config=config, retry=retry, job_retry=None, timeout=seconds
                )
                rows = [row.values() for row in job.result(retry=retry, job_retry=None, timeout=seconds)]
            left -= job.total_bytes_billed or 0
            return rows

        yield ask


@contextmanager
def bigquery_client(url: str) -> Iterator[Any]:
    """As `gcloud auth application-default login` signed in, or at the emulator in BIGQUERY_EMULATOR_HOST."""
    try:
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import bigquery
    except ImportError as error:
        raise NeverAnswers("this needs BigQuery's client: uv sync --extra bigquery") from error
    emulated = AnonymousCredentials() if os.environ.get("BIGQUERY_EMULATOR_HOST") else None
    with refusals():
        client = bigquery.Client(project=urlsplit(url).netloc, credentials=emulated)
        with closing(client):
            yield client


@contextmanager
def refusals() -> Iterator[None]:
    from google.api_core.exceptions import GoogleAPIError
    from google.auth.exceptions import GoogleAuthError
    from requests import RequestException

    try:
        yield
    except (GoogleAPIError, GoogleAuthError, RequestException, TimeoutError) as error:
        raise (TooDear if "limit for bytes billed" in str(error) else CannotAsk)(str(error)) from error
