from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from .accounts import AccountService


@dataclass(frozen=True, slots=True)
class Reservation:
    unit_price_cents: int
    reserved_amount_cents: int
    balance_after_cents: int


@dataclass(frozen=True, slots=True)
class Settlement:
    final_amount_cents: int
    refund_amount_cents: int
    balance_after_cents: int


@dataclass(frozen=True, slots=True)
class _StoredReservation:
    user_id: int
    plan_id: int
    image_count: int
    unit_price_cents: int
    reserved_amount_cents: int


class BillingService:
    def __init__(self, connection: Any) -> None:
        self.connection = connection
        if hasattr(connection, "balances"):
            if not hasattr(connection, "price_cents"):
                connection.price_cents = 0
            if not hasattr(connection, "price_cents_by_admin"):
                connection.price_cents_by_admin = {}
            if not hasattr(connection, "reservations"):
                connection.reservations = {}
            if not hasattr(connection, "settled_plans"):
                connection.settled_plans = set()
            if not hasattr(connection, "settlements"):
                connection.settlements = {}
            if not hasattr(connection, "billing_lock"):
                connection.billing_lock = RLock()

    def set_price(self, admin_user_id: int, image_price_cents: int) -> None:
        if image_price_cents <= 0:
            raise ValueError("INVALID_PRICE")

        if hasattr(self.connection, "balances"):
            with self.connection.billing_lock:
                AccountService(self.connection)._require_admin_id(admin_user_id)
                self.connection.price_cents = image_price_cents
                self.connection.price_cents_by_admin[int(admin_user_id)] = image_price_cents
            return

        AccountService(self.connection)._require_admin_id(admin_user_id)
        self.connection.execute("SELECT pg_advisory_xact_lock(420260620)", ())
        self.connection.execute(
            "UPDATE price_settings SET active = false WHERE active = true AND created_by = %s",
            (admin_user_id,),
        )
        self.connection.execute(
            """
            INSERT INTO price_settings (image_price_cents, active, created_by)
            VALUES (%s, true, %s)
            """,
            (image_price_cents, admin_user_id),
        )

    def current_price(self) -> int:
        if hasattr(self.connection, "balances"):
            return int(self.connection.price_cents)

        row = self.connection.execute(
            """
            SELECT image_price_cents
            FROM price_settings
            WHERE active = true
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (),
        ).fetchone()
        if row is None:
            return 0
        return int(row["image_price_cents"])

    def current_price_for_user(self, user_id: int) -> int:
        if hasattr(self.connection, "balances"):
            return self._current_fake_price_for_user(user_id)

        admin_id = self._postgres_main_admin_id_for_user(user_id)
        if admin_id is None:
            return self.current_price()
        row = self.connection.execute(
            """
            SELECT image_price_cents
            FROM price_settings
            WHERE active = true AND created_by = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (admin_id,),
        ).fetchone()
        if row is None:
            return 0
        return int(row["image_price_cents"])

    def reserve(self, user_id: int, plan_id: int, image_count: int, description: str) -> Reservation:
        if image_count <= 0:
            raise ValueError("INVALID_IMAGE_COUNT")

        if hasattr(self.connection, "balances"):
            return self._reserve_fake(user_id, plan_id, image_count, description)
        return self._reserve_postgres(user_id, plan_id, image_count, description)

    def settle(self, user_id: int, plan_id: int, success_count: int, failed_count: int) -> Settlement:
        if success_count < 0 or failed_count < 0:
            raise ValueError("INVALID_IMAGE_COUNT")

        if hasattr(self.connection, "balances"):
            return self._settle_fake(user_id, plan_id, success_count, failed_count)
        return self._settle_postgres(user_id, plan_id, success_count, failed_count)

    def _reserve_fake(self, user_id: int, plan_id: int, image_count: int, description: str) -> Reservation:
        with self.connection.billing_lock:
            if user_id not in self.connection.balances:
                raise ValueError("ACCOUNT_NOT_FOUND")
            if plan_id in self.connection.reservations:
                raise ValueError("PLAN_ALREADY_RESERVED")

            unit_price = self._current_fake_price_for_user(user_id)
            if unit_price <= 0:
                raise ValueError("PRICE_NOT_CONFIGURED")
            reserved_amount = unit_price * image_count
            current_balance = int(self.connection.balances[user_id])
            if current_balance < reserved_amount:
                raise ValueError("INSUFFICIENT_BALANCE")

            balance_after = current_balance - reserved_amount
            self.connection.balances[user_id] = balance_after
            self.connection.reservations[plan_id] = _StoredReservation(
                user_id=user_id,
                plan_id=plan_id,
                image_count=image_count,
                unit_price_cents=unit_price,
                reserved_amount_cents=reserved_amount,
            )
            if hasattr(self.connection, "plans") and plan_id in self.connection.plans:
                plan = self.connection.plans[plan_id]
                self.connection.plans[plan_id] = replace(
                    plan,
                    status="reserved",
                    estimated_image_count=image_count,
                    unit_price_cents=unit_price,
                    reserved_amount_cents=reserved_amount,
                )
            self.connection.ledger.append(
                {
                    "user_id": user_id,
                    "type": "reserve",
                    "amount_cents": -reserved_amount,
                    "balance_after_cents": balance_after,
                    "plan_id": plan_id,
                    "description": description,
                    "created_by": None,
                    "created_at": datetime.now(timezone.utc),
                }
            )
            return Reservation(
                unit_price_cents=unit_price,
                reserved_amount_cents=reserved_amount,
                balance_after_cents=balance_after,
            )

    def _current_fake_price_for_user(self, user_id: int) -> int:
        user = None
        if hasattr(self.connection, "users"):
            user = self.connection.users.get(user_id)
            if user is None:
                for candidate in self.connection.users.values():
                    if int(candidate["id"]) == int(user_id):
                        user = candidate
                        break
        if user is None:
            return int(self.connection.price_cents)
        admin_id = int(user["id"]) if user.get("role") == "admin" else user.get("parent_user_id")
        if admin_id is None and user.get("role") != "admin":
            admin_ids = [int(candidate["id"]) for candidate in self.connection.users.values() if candidate.get("role") == "admin"]
            admin_id = min(admin_ids) if admin_ids else None
        if admin_id is None:
            return int(self.connection.price_cents)
        prices = getattr(self.connection, "price_cents_by_admin", {})
        return int(prices.get(int(admin_id), self.connection.price_cents))

    def _postgres_main_admin_id_for_user(self, user_id: int) -> int | None:
        row = self.connection.execute(
            "SELECT id, role, parent_user_id FROM users WHERE id = %s",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        if row["role"] == "admin":
            return int(row["id"])
        parent_user_id = row.get("parent_user_id")
        if parent_user_id is not None:
            return int(parent_user_id)
        row = self.connection.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1",
            (),
        ).fetchone()
        return int(row["id"]) if row else None

    def _reserve_postgres(self, user_id: int, plan_id: int, image_count: int, description: str) -> Reservation:
        plan_row = self.connection.execute(
            """
            SELECT status, reserved_amount_cents
            FROM generation_plans
            WHERE id = %s AND user_id = %s
            FOR UPDATE
            """,
            (plan_id, user_id),
        ).fetchone()
        if plan_row is None:
            raise ValueError("PLAN_NOT_FOUND")
        if plan_row["status"] != "draft" or int(plan_row["reserved_amount_cents"]) > 0:
            raise ValueError("PLAN_ALREADY_RESERVED")

        unit_price = self.current_price_for_user(user_id)
        if unit_price <= 0:
            raise ValueError("PRICE_NOT_CONFIGURED")
        reserved_amount = unit_price * image_count
        row = self.connection.execute(
            """
            SELECT balance_cents
            FROM account_balances
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("ACCOUNT_NOT_FOUND")

        current_balance = int(row["balance_cents"])
        if current_balance < reserved_amount:
            raise ValueError("INSUFFICIENT_BALANCE")

        balance_after = current_balance - reserved_amount
        self.connection.execute(
            "UPDATE account_balances SET balance_cents = %s, updated_at = now() WHERE user_id = %s",
            (balance_after, user_id),
        )
        self.connection.execute(
            """
            UPDATE generation_plans
            SET status = 'reserved',
                estimated_image_count = %s,
                unit_price_cents = %s,
                reserved_amount_cents = %s
            WHERE id = %s AND user_id = %s
            """,
            (image_count, unit_price, reserved_amount, plan_id, user_id),
        )
        self.connection.execute(
            """
            INSERT INTO billing_ledger
                (user_id, type, amount_cents, balance_after_cents, plan_id, description, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (user_id, "reserve", -reserved_amount, balance_after, plan_id, description, None),
        )
        return Reservation(
            unit_price_cents=unit_price,
            reserved_amount_cents=reserved_amount,
            balance_after_cents=balance_after,
        )

    def _settle_fake(self, user_id: int, plan_id: int, success_count: int, failed_count: int) -> Settlement:
        with self.connection.billing_lock:
            reservation = self.connection.reservations.get(plan_id)
            if reservation is None or reservation.user_id != user_id:
                raise ValueError("RESERVATION_NOT_FOUND")
            if success_count + failed_count != reservation.image_count:
                raise ValueError("SETTLEMENT_COUNT_MISMATCH")

            final_amount = reservation.unit_price_cents * success_count
            if final_amount > reservation.reserved_amount_cents:
                raise ValueError("SETTLEMENT_AMOUNT_EXCEEDS_RESERVATION")
            refund_amount = max(reservation.reserved_amount_cents - final_amount, 0)
            if plan_id in self.connection.settled_plans:
                stored_settlement = self.connection.settlements.get(plan_id) if hasattr(self.connection, "settlements") else None
                if stored_settlement is not None:
                    return stored_settlement
                plan = getattr(self.connection, "plans", {}).get(plan_id) if hasattr(self.connection, "plans") else None
                return Settlement(
                    final_amount_cents=int(getattr(plan, "final_amount_cents", final_amount)) if plan is not None else final_amount,
                    refund_amount_cents=int(getattr(plan, "refund_amount_cents", refund_amount)) if plan is not None else refund_amount,
                    balance_after_cents=int(self.connection.balances[user_id]),
                )

            balance_after_settle = int(self.connection.balances[user_id])
            self.connection.ledger.append(
                {
                    "user_id": user_id,
                    "type": "settle",
                    "amount_cents": 0,
                    "balance_after_cents": balance_after_settle,
                    "plan_id": plan_id,
                    "description": f"结算成功 {success_count} 张，失败 {failed_count} 张",
                    "created_by": None,
                    "created_at": datetime.now(timezone.utc),
                }
            )
            if refund_amount > 0:
                balance_after_settle += refund_amount
                self.connection.balances[user_id] = balance_after_settle
                self.connection.ledger.append(
                    {
                        "user_id": user_id,
                        "type": "refund",
                        "amount_cents": refund_amount,
                        "balance_after_cents": balance_after_settle,
                        "plan_id": plan_id,
                        "description": f"退还失败 {failed_count} 张",
                        "created_by": None,
                        "created_at": datetime.now(timezone.utc),
                    }
                )
            self.connection.settled_plans.add(plan_id)
            settlement = Settlement(
                final_amount_cents=final_amount,
                refund_amount_cents=refund_amount,
                balance_after_cents=balance_after_settle,
            )
            self.connection.settlements[plan_id] = settlement
            return settlement

    def _settle_postgres(self, user_id: int, plan_id: int, success_count: int, failed_count: int) -> Settlement:
        plan_row = self.connection.execute(
            """
            SELECT status,
                   estimated_image_count,
                   unit_price_cents,
                   reserved_amount_cents,
                   final_amount_cents,
                   refund_amount_cents,
                   settled
            FROM generation_plans
            WHERE id = %s AND user_id = %s
            FOR UPDATE
            """,
            (plan_id, user_id),
        ).fetchone()
        if plan_row is None:
            raise ValueError("PLAN_NOT_FOUND")

        reserved_amount = int(plan_row["reserved_amount_cents"])
        if reserved_amount <= 0 or plan_row["status"] not in {"reserved", "running", "completed", "failed"}:
            raise ValueError("RESERVATION_NOT_FOUND")
        if success_count + failed_count != int(plan_row["estimated_image_count"]):
            raise ValueError("SETTLEMENT_COUNT_MISMATCH")

        balance_row = self.connection.execute(
            """
            SELECT balance_cents
            FROM account_balances
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        ).fetchone()
        if balance_row is None:
            raise ValueError("ACCOUNT_NOT_FOUND")

        current_balance = int(balance_row["balance_cents"])
        unit_price = int(plan_row["unit_price_cents"])
        final_amount = unit_price * success_count
        if final_amount > reserved_amount:
            raise ValueError("SETTLEMENT_AMOUNT_EXCEEDS_RESERVATION")
        refund_amount = max(reserved_amount - final_amount, 0)

        if plan_row["settled"]:
            settled_final_amount = int(plan_row["final_amount_cents"])
            return Settlement(
                final_amount_cents=settled_final_amount,
                refund_amount_cents=int(plan_row.get("refund_amount_cents", max(reserved_amount - settled_final_amount, 0))),
                balance_after_cents=current_balance,
            )

        self.connection.execute(
            """
            INSERT INTO billing_ledger
                (user_id, type, amount_cents, balance_after_cents, plan_id, description, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                user_id,
                "settle",
                0,
                current_balance,
                plan_id,
                f"结算成功 {success_count} 张，失败 {failed_count} 张",
                None,
            ),
        )

        balance_after = current_balance
        if refund_amount > 0:
            balance_after += refund_amount
            self.connection.execute(
                "UPDATE account_balances SET balance_cents = %s, updated_at = now() WHERE user_id = %s",
                (balance_after, user_id),
            )
            self.connection.execute(
                """
                INSERT INTO billing_ledger
                    (user_id, type, amount_cents, balance_after_cents, plan_id, description, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    "refund",
                    refund_amount,
                    balance_after,
                    plan_id,
                    f"退还失败 {failed_count} 张",
                    None,
                ),
            )

        self.connection.execute(
            """
            UPDATE generation_plans
            SET success_image_count = %s,
                failed_image_count = %s,
                final_amount_cents = %s,
                refund_amount_cents = %s,
                settled = true,
                finished_at = COALESCE(finished_at, now())
            WHERE id = %s AND user_id = %s
            """,
            (success_count, failed_count, final_amount, refund_amount, plan_id, user_id),
        )
        return Settlement(
            final_amount_cents=final_amount,
            refund_amount_cents=refund_amount,
            balance_after_cents=balance_after,
        )
