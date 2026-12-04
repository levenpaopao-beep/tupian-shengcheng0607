from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UserContext:
    id: int
    username: str
    role: str
    status: str
    parent_user_id: int | None = None


def require_login(user: UserContext | None) -> UserContext:
    if user is None or user.status != "active":
        raise PermissionError("LOGIN_REQUIRED")
    return user


def require_admin(user: UserContext | None) -> UserContext:
    user = require_login(user)
    if user.role != "admin":
        raise PermissionError("ADMIN_REQUIRED")
    return user
