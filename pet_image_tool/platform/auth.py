from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets

import bcrypt
from psycopg import Connection

from .security import UserContext


SESSION_SECONDS = 60 * 60 * 24 * 7


def hash_password(password: str) -> str:
    password_bytes = password.encode("utf-8")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (TypeError, ValueError):
        return False


def create_session(connection: Connection, user_id: int) -> str:
    session_id = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS)
    connection.execute("DELETE FROM sessions WHERE expires_at <= now()", ())
    connection.execute(
        "INSERT INTO sessions (id, user_id, expires_at) VALUES (%s, %s, %s)",
        (session_id, user_id, expires_at),
    )
    return session_id


def load_session_user(connection: Connection, session_id: str) -> UserContext | None:
    if not session_id:
        return None
    row = connection.execute(
        """
        SELECT users.id, users.username, users.role, users.status, users.parent_user_id
        FROM sessions
        JOIN users ON users.id = sessions.user_id
        WHERE sessions.id = %s AND sessions.expires_at > now() AND users.status = 'active'
        """,
        (session_id,),
    ).fetchone()
    if not row:
        return None
    return UserContext(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        status=row["status"],
        parent_user_id=row.get("parent_user_id"),
    )


def delete_session(connection: Connection, session_id: str) -> None:
    connection.execute("DELETE FROM sessions WHERE id = %s", (session_id,))
