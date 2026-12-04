from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from contextlib import nullcontext
from typing import Any

from .auth import hash_password


@dataclass(frozen=True, slots=True)
class AccountUser:
    id: int
    username: str
    role: str
    status: str
    parent_user_id: int | None = None


class AccountService:
    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def create_admin(self, username: str, password: str) -> AccountUser:
        return self._create_user(username, password, role="admin")

    def register_user(self, username: str, password: str) -> AccountUser:
        return self._create_user(username, password, role="user")

    def create_subaccount(self, admin_user_id: int, username: str, password: str) -> AccountUser:
        parent_user_id = self._require_admin_id(admin_user_id)
        return self._create_user(username, password, role="user", parent_user_id=parent_user_id, min_password_length=4)

    def can_manage_account(self, admin_user_id: int, target_user_id: int) -> bool:
        admin_id = self._require_admin_id(admin_user_id)
        target_user = self._fake_user_by_id(target_user_id) if hasattr(self.connection, "users") else self._postgres_user_by_id(target_user_id)
        return self._admin_can_adjust_target(admin_id, target_user)

    def _create_user(self, username: str, password: str, role: str, parent_user_id: int | None = None, min_password_length: int = 6) -> AccountUser:
        username = username.strip()
        if not username or len(password) < min_password_length:
            raise ValueError("INVALID_ACCOUNT_INPUT")

        password_hash = hash_password(password)
        if hasattr(self.connection, "users"):
            for user in self.connection.users.values():
                if user["username"] == username:
                    raise ValueError("USERNAME_ALREADY_EXISTS")

            user_id = self.connection.next_user_id
            self.connection.next_user_id += 1
            resolved_parent_id = None if role == "admin" else parent_user_id if parent_user_id is not None else self._fake_main_admin_id()
            self.connection.users[user_id] = {
                "id": user_id,
                "username": username,
                "password_hash": password_hash,
                "role": role,
                "status": "active",
                "parent_user_id": resolved_parent_id,
            }
            self.connection.balances[user_id] = 0
            return AccountUser(id=user_id, username=username, role=role, status="active", parent_user_id=resolved_parent_id)

        existing_user = self.connection.execute(
            "SELECT id FROM users WHERE username = %s",
            (username,),
        ).fetchone()
        if existing_user:
            raise ValueError("USERNAME_ALREADY_EXISTS")

        resolved_parent_id = None if role == "admin" else parent_user_id if parent_user_id is not None else self._postgres_main_admin_id()
        row = self.connection.execute(
            """
            INSERT INTO users (username, password_hash, role, status, parent_user_id)
            VALUES (%s, %s, %s, 'active', %s)
            RETURNING id, username, role, status, parent_user_id
            """,
            (username, password_hash, role, resolved_parent_id),
        ).fetchone()
        self.connection.execute(
            "INSERT INTO account_balances (user_id, balance_cents) VALUES (%s, 0)",
            (row["id"],),
        )
        return AccountUser(id=row["id"], username=row["username"], role=row["role"], status=row["status"], parent_user_id=row.get("parent_user_id"))

    def _require_admin_id(self, admin_user_id: int) -> int:
        if hasattr(self.connection, "users"):
            admin = self.connection.users.get(admin_user_id)
            if admin is None:
                for candidate in self.connection.users.values():
                    if int(candidate["id"]) == int(admin_user_id):
                        admin = candidate
                        break
            if admin is None or admin.get("role") != "admin" or admin.get("status") != "active":
                raise ValueError("ADMIN_ACCOUNT_REQUIRED")
            return int(admin["id"])

        row = self.connection.execute(
            "SELECT id FROM users WHERE id = %s AND role = 'admin' AND status = 'active'",
            (admin_user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("ADMIN_ACCOUNT_REQUIRED")
        return int(row["id"])

    def adjust_balance(self, admin_user_id: int, target_user_id: int, amount_cents: int, description: str) -> int:
        if amount_cents == 0:
            raise ValueError("AMOUNT_REQUIRED")

        ledger_type = "recharge" if amount_cents > 0 else "admin_adjust"
        if hasattr(self.connection, "balances"):
            lock = getattr(self.connection, "billing_lock", nullcontext())
            with lock:
                admin_id = self._require_admin_id(admin_user_id)
                if target_user_id not in self.connection.balances:
                    raise ValueError("ACCOUNT_NOT_FOUND")
                if not self.can_manage_account(admin_id, target_user_id):
                    raise ValueError("TARGET_ACCOUNT_FORBIDDEN")

                current = self.connection.balances[target_user_id]
                new_balance = current + amount_cents
                if new_balance < 0:
                    raise ValueError("BALANCE_CANNOT_BE_NEGATIVE")

                self.connection.balances[target_user_id] = new_balance
                self.connection.ledger.append(
                    {
                        "user_id": target_user_id,
                        "type": ledger_type,
                        "amount_cents": amount_cents,
                        "balance_after_cents": new_balance,
                        "description": description,
                        "created_by": admin_id,
                        "created_at": datetime.now(timezone.utc),
                    }
                )
                return new_balance

        admin_id = self._require_admin_id(admin_user_id)
        target_user = self._postgres_user_by_id(target_user_id)
        if target_user is None:
            raise ValueError("ACCOUNT_NOT_FOUND")
        if not self.can_manage_account(admin_id, target_user_id):
            raise ValueError("TARGET_ACCOUNT_FORBIDDEN")

        row = self.connection.execute(
            "SELECT balance_cents FROM account_balances WHERE user_id = %s FOR UPDATE",
            (target_user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("ACCOUNT_NOT_FOUND")

        current = row["balance_cents"]
        new_balance = current + amount_cents
        if new_balance < 0:
            raise ValueError("BALANCE_CANNOT_BE_NEGATIVE")

        self.connection.execute(
            "UPDATE account_balances SET balance_cents = %s, updated_at = now() WHERE user_id = %s",
            (new_balance, target_user_id),
        )
        self.connection.execute(
            """
            INSERT INTO billing_ledger (user_id, type, amount_cents, balance_after_cents, description, created_by)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (target_user_id, ledger_type, amount_cents, new_balance, description, admin_id),
        )
        return new_balance

    def update_user_status(self, target_user_id: int, status: str, *, admin_user_id: int | None = None) -> AccountUser:
        if status not in {"active", "disabled"}:
            raise ValueError("INVALID_ACCOUNT_STATUS")

        if hasattr(self.connection, "users"):
            user = self.connection.users.get(target_user_id)
            if user is None:
                for candidate in self.connection.users.values():
                    if int(candidate["id"]) == int(target_user_id):
                        user = candidate
                        break
            if user is None:
                raise ValueError("ACCOUNT_NOT_FOUND")
            if admin_user_id is not None:
                admin_id = self._require_admin_id(admin_user_id)
                if not self._admin_can_adjust_target(admin_id, user):
                    raise ValueError("TARGET_ACCOUNT_FORBIDDEN")
            user["status"] = status
            return AccountUser(
                id=int(user["id"]),
                username=str(user["username"]),
                role=str(user["role"]),
                status=str(user["status"]),
                parent_user_id=self._optional_int(user.get("parent_user_id")),
            )

        if admin_user_id is not None:
            admin_id = self._require_admin_id(admin_user_id)
            target_user = self._postgres_user_by_id(target_user_id, for_update=True)
            if target_user is None:
                raise ValueError("ACCOUNT_NOT_FOUND")
            if not self._admin_can_adjust_target(admin_id, target_user):
                raise ValueError("TARGET_ACCOUNT_FORBIDDEN")

        row = self.connection.execute(
            """
            UPDATE users
            SET status = %s
            WHERE id = %s
            RETURNING id, username, role, status, parent_user_id
            """,
            (status, target_user_id),
        ).fetchone()
        if row is None:
            raise ValueError("ACCOUNT_NOT_FOUND")
        return AccountUser(id=row["id"], username=row["username"], role=row["role"], status=row["status"], parent_user_id=row.get("parent_user_id"))

    def _fake_main_admin_id(self) -> int | None:
        admin_ids = [int(user["id"]) for user in self.connection.users.values() if user.get("role") == "admin"]
        return min(admin_ids) if admin_ids else None

    def _fake_user_by_id(self, user_id: int) -> dict[str, object] | None:
        user = self.connection.users.get(user_id)
        if user is not None:
            return user
        for candidate in self.connection.users.values():
            if int(candidate["id"]) == int(user_id):
                return candidate
        return None

    def _postgres_user_by_id(self, user_id: int, *, for_update: bool = False) -> dict[str, object] | None:
        lock_clause = " FOR UPDATE" if for_update else ""
        row = self.connection.execute(
            f"SELECT id, role, parent_user_id FROM users WHERE id = %s{lock_clause}",
            (user_id,),
        ).fetchone()
        return row

    def _admin_can_adjust_target(self, admin_user_id: int, target_user: dict[str, object] | None) -> bool:
        if target_user is None:
            return False
        target_id = int(target_user["id"])
        if target_id == int(admin_user_id):
            return True
        if str(target_user.get("role", "")) == "admin":
            return False
        return True

    def _postgres_main_admin_id(self) -> int | None:
        row = self.connection.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1",
            (),
        ).fetchone()
        return self._optional_int(row.get("id")) if row else None

    @staticmethod
    def _optional_int(value: object) -> int | None:
        return None if value is None or value == "" else int(value)
