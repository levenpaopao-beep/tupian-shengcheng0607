from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row


SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def database_url() -> str:
    value = os.environ.get("PET_IMAGE_TOOL_DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError("PET_IMAGE_TOOL_DATABASE_URL is not set")
    return value


def open_connection(url: str | None = None) -> Connection:
    return psycopg.connect(url or database_url(), row_factory=dict_row)


@contextmanager
def connect(url: str | None = None) -> Iterator[Connection]:
    connection = open_connection(url)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def apply_schema(connection: Connection) -> None:
    connection.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
