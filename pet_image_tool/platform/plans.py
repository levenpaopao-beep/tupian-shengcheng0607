from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from typing import Any


@dataclass(frozen=True, slots=True)
class GenerationPlan:
    id: int
    user_id: int
    status: str
    product_root: str
    product_names: list[str]
    model_names: list[str]
    scene_names: list[str]
    estimated_image_count: int
    unit_price_cents: int
    reserved_amount_cents: int
    success_image_count: int = 0
    failed_image_count: int = 0
    final_amount_cents: int = 0
    refund_amount_cents: int = 0
    settled: bool = False
    created_at: Any = None
    started_at: Any = None
    finished_at: Any = None


@dataclass(frozen=True, slots=True)
class GenerationRecord:
    id: int
    plan_id: int
    user_id: int
    product_name: str
    style_name: str
    model_name: str
    scene_name: str
    view: str
    output_path: str
    status: str
    error_message: str = ""
    created_at: Any = None
    finished_at: Any = None


class PlanService:
    def __init__(self, connection: Any) -> None:
        self.connection = connection
        if self._uses_fake_storage():
            if not hasattr(connection, "plans"):
                connection.plans = {}
            if not hasattr(connection, "next_plan_id"):
                connection.next_plan_id = 1
            if not hasattr(connection, "records"):
                connection.records = []
            if not hasattr(connection, "next_record_id"):
                connection.next_record_id = 1

    def create_plan(
        self,
        user_id: int,
        product_root: str,
        product_names: list[str],
        model_names: list[str],
        scene_names: list[str],
        estimated_image_count: int,
        unit_price_cents: int,
        reserved_amount_cents: int,
    ) -> GenerationPlan:
        if estimated_image_count <= 0:
            raise ValueError("INVALID_IMAGE_COUNT")

        if self._uses_fake_storage():
            plan_id = int(self.connection.next_plan_id)
            self.connection.next_plan_id += 1
            plan = GenerationPlan(
                id=plan_id,
                user_id=user_id,
                status=self._initial_status(reserved_amount_cents),
                product_root=product_root,
                product_names=list(product_names),
                model_names=list(model_names),
                scene_names=list(scene_names),
                estimated_image_count=estimated_image_count,
                unit_price_cents=unit_price_cents,
                reserved_amount_cents=reserved_amount_cents,
                created_at=datetime.now(timezone.utc),
            )
            self.connection.plans[plan_id] = plan
            return plan

        row = self.connection.execute(
            """
            INSERT INTO generation_plans (
                user_id,
                status,
                product_root,
                product_names_json,
                model_names_json,
                scene_names_json,
                estimated_image_count,
                unit_price_cents,
                reserved_amount_cents
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                user_id,
                self._initial_status(reserved_amount_cents),
                product_root,
                json.dumps(product_names, ensure_ascii=False),
                json.dumps(model_names, ensure_ascii=False),
                json.dumps(scene_names, ensure_ascii=False),
                estimated_image_count,
                unit_price_cents,
                reserved_amount_cents,
            ),
        ).fetchone()
        return self._plan_from_row(row)

    def add_record(
        self,
        plan_id: int,
        user_id: int,
        product_name: str = "",
        style_name: str = "",
        model_name: str = "",
        scene_name: str = "",
        view: str = "",
        output_path: str = "",
        status: str = "queued",
        error_message: str = "",
    ) -> GenerationRecord:
        if self._uses_fake_storage():
            plan = self._fake_plan(plan_id)
            if plan.user_id != user_id:
                raise ValueError("PLAN_NOT_FOUND")
            record_id = int(self.connection.next_record_id)
            self.connection.next_record_id += 1
            record = GenerationRecord(
                id=record_id,
                plan_id=plan_id,
                user_id=user_id,
                product_name=product_name,
                style_name=style_name,
                model_name=model_name,
                scene_name=scene_name,
                view=view,
                output_path=output_path,
                status=status,
                error_message=error_message,
                created_at=datetime.now(timezone.utc),
            )
            self.connection.records.append(record)
            return record

        plan_user_id = self._postgres_plan_user_id(plan_id)
        if plan_user_id is None or plan_user_id != int(user_id):
            raise ValueError("PLAN_NOT_FOUND")

        row = self.connection.execute(
            """
            INSERT INTO generation_records (
                plan_id,
                user_id,
                product_name,
                style_name,
                model_name,
                scene_name,
                view,
                output_path,
                status,
                error_message
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                plan_id,
                user_id,
                product_name,
                style_name,
                model_name,
                scene_name,
                view,
                output_path,
                status,
                error_message,
            ),
        ).fetchone()
        return self._record_from_row(row)

    def list_user_plans(self, user_id: int) -> list[GenerationPlan]:
        if self._uses_fake_storage():
            return [plan for plan in self.connection.plans.values() if plan.user_id == user_id]

        rows = self.connection.execute(
            """
            SELECT *
            FROM generation_plans
            WHERE user_id = %s
            ORDER BY created_at, id
            """,
            (user_id,),
        ).fetchall()
        self._close_read_transaction()
        return [self._plan_from_row(row) for row in rows]

    def list_admin_plans(self, admin_user_id: int | None = None) -> list[GenerationPlan]:
        if self._uses_fake_storage():
            if admin_user_id is not None and hasattr(self.connection, "users"):
                admin_ids = [int(user["id"]) for user in self.connection.users.values() if user.get("role") == "admin"]
                main_admin_id = min(admin_ids) if admin_ids else None
                manageable_user_ids = {
                    int(user["id"])
                    for user in self.connection.users.values()
                    if int(user["id"]) == int(admin_user_id)
                    or user.get("parent_user_id") == int(admin_user_id)
                    or (user.get("parent_user_id") is None and user.get("role") != "admin" and main_admin_id == int(admin_user_id))
                }
                return [plan for plan in self.connection.plans.values() if int(plan.user_id) in manageable_user_ids]
            return list(self.connection.plans.values())

        where_clause = ""
        params: tuple[object, ...] = ()
        if admin_user_id is not None:
            where_clause = """
            WHERE user_id = %s
               OR user_id IN (
                    SELECT id
                    FROM users
                    WHERE parent_user_id = %s
                       OR (
                            parent_user_id IS NULL
                            AND role <> 'admin'
                            AND %s = (SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1)
                       )
               )
            """
            params = (admin_user_id, admin_user_id, admin_user_id)
        rows = self.connection.execute(
            f"""
            SELECT *
            FROM generation_plans
            {where_clause}
            ORDER BY created_at, id
            """,
            params,
        ).fetchall()
        self._close_read_transaction()
        return [self._plan_from_row(row) for row in rows]

    def mark_running(self, plan_id: int, user_id: int | None = None) -> GenerationPlan:
        if self._uses_fake_storage():
            plan = self._fake_plan(plan_id)
            if user_id is not None and plan.user_id != user_id:
                raise ValueError("PLAN_NOT_FOUND")
            updated = replace(plan, status="running", started_at=datetime.now(timezone.utc))
            self.connection.plans[plan_id] = updated
            return updated

        row = self.connection.execute(
            """
            UPDATE generation_plans
            SET status = 'running',
                started_at = COALESCE(started_at, now())
            WHERE id = %s
              AND (%s IS NULL OR user_id = %s)
            RETURNING *
            """,
            (plan_id, user_id, user_id),
        ).fetchone()
        if row is None:
            raise ValueError("PLAN_NOT_FOUND")
        return self._plan_from_row(row)

    def mark_completed(
        self,
        plan_id: int,
        user_id: int | None = None,
        *,
        success_count: int,
        failed_count: int,
        final_amount_cents: int,
        refund_amount_cents: int,
    ) -> GenerationPlan:
        if self._uses_fake_storage():
            plan = self._fake_plan(plan_id)
            if user_id is not None and plan.user_id != user_id:
                raise ValueError("PLAN_NOT_FOUND")
            updated = replace(
                plan,
                status="completed",
                success_image_count=success_count,
                failed_image_count=failed_count,
                final_amount_cents=final_amount_cents,
                refund_amount_cents=refund_amount_cents,
                finished_at=datetime.now(timezone.utc),
            )
            self.connection.plans[plan_id] = updated
            return updated

        row = self.connection.execute(
            """
            UPDATE generation_plans
            SET status = 'completed',
                success_image_count = %s,
                failed_image_count = %s,
                final_amount_cents = %s,
                refund_amount_cents = %s,
                finished_at = now()
            WHERE id = %s
              AND (%s IS NULL OR user_id = %s)
            RETURNING *
            """,
            (success_count, failed_count, final_amount_cents, refund_amount_cents, plan_id, user_id, user_id),
        ).fetchone()
        if row is None:
            raise ValueError("PLAN_NOT_FOUND")
        return self._plan_from_row(row)

    def mark_record_results(self, plan_id: int, user_id: int | None = None, *, success_count: int, failed_count: int) -> None:
        if success_count < 0 or failed_count < 0:
            raise ValueError("INVALID_RECORD_COUNTS")
        if self._uses_fake_storage():
            plan = self._fake_plan(plan_id)
            if user_id is not None and plan.user_id != user_id:
                raise ValueError("PLAN_NOT_FOUND")
            matching_records = [record for record in self.connection.records if record.plan_id == plan_id]
            if len(matching_records) < success_count + failed_count:
                raise ValueError("RECORD_COUNT_MISMATCH")
            updated_records = []
            success_remaining = success_count
            failed_remaining = failed_count
            for record in self.connection.records:
                if record.plan_id != plan_id:
                    updated_records.append(record)
                    continue
                if success_remaining > 0:
                    updated_records.append(replace(record, status="success", finished_at=datetime.now(timezone.utc)))
                    success_remaining -= 1
                elif failed_remaining > 0:
                    updated_records.append(replace(record, status="failed", finished_at=datetime.now(timezone.utc)))
                    failed_remaining -= 1
                else:
                    updated_records.append(record)
            self.connection.records = updated_records
            return

        row = self.connection.execute(
            """
            WITH ordered AS (
                SELECT id,
                       row_number() OVER (ORDER BY id) AS row_index
                FROM generation_records
                WHERE plan_id = %s
                  AND (%s IS NULL OR user_id = %s)
            )
            UPDATE generation_records
            SET status = CASE
                    WHEN ordered.row_index <= %s THEN 'success'
                    WHEN ordered.row_index <= %s THEN 'failed'
                    ELSE generation_records.status
                END,
                finished_at = CASE
                    WHEN ordered.row_index <= %s THEN now()
                    ELSE generation_records.finished_at
                END
            FROM ordered
            WHERE generation_records.id = ordered.id
            RETURNING generation_records.id
            """,
            (plan_id, user_id, user_id, success_count, success_count + failed_count, success_count + failed_count),
        ).fetchall()
        if len(row) < success_count + failed_count:
            raise ValueError("RECORD_COUNT_MISMATCH")

    def _uses_fake_storage(self) -> bool:
        return not hasattr(self.connection, "execute")

    def _close_read_transaction(self) -> None:
        rollback = getattr(self.connection, "rollback", None)
        if callable(rollback):
            rollback()

    def _fake_plan(self, plan_id: int) -> GenerationPlan:
        try:
            return self.connection.plans[plan_id]
        except KeyError as exc:
            raise ValueError("PLAN_NOT_FOUND") from exc

    def _postgres_plan_user_id(self, plan_id: int) -> int | None:
        row = self.connection.execute(
            "SELECT user_id FROM generation_plans WHERE id = %s",
            (plan_id,),
        ).fetchone()
        if row is None:
            return None
        return int(row["user_id"])

    @staticmethod
    def _initial_status(reserved_amount_cents: int) -> str:
        return "reserved" if reserved_amount_cents > 0 else "draft"

    @classmethod
    def _plan_from_row(cls, row: dict[str, Any] | None) -> GenerationPlan:
        if row is None:
            raise ValueError("PLAN_NOT_FOUND")
        return GenerationPlan(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            status=str(row["status"]),
            product_root=str(row["product_root"]),
            product_names=cls._json_list(row["product_names_json"]),
            model_names=cls._json_list(row["model_names_json"]),
            scene_names=cls._json_list(row["scene_names_json"]),
            estimated_image_count=int(row["estimated_image_count"]),
            unit_price_cents=int(row["unit_price_cents"]),
            reserved_amount_cents=int(row["reserved_amount_cents"]),
            success_image_count=int(row["success_image_count"]),
            failed_image_count=int(row["failed_image_count"]),
            final_amount_cents=int(row["final_amount_cents"]),
            refund_amount_cents=int(row["refund_amount_cents"]),
            settled=bool(row["settled"]),
            created_at=row.get("created_at"),
            started_at=row.get("started_at"),
            finished_at=row.get("finished_at"),
        )

    @staticmethod
    def _record_from_row(row: dict[str, Any] | None) -> GenerationRecord:
        if row is None:
            raise ValueError("RECORD_NOT_FOUND")
        return GenerationRecord(
            id=int(row["id"]),
            plan_id=int(row["plan_id"]),
            user_id=int(row["user_id"]),
            product_name=str(row["product_name"]),
            style_name=str(row["style_name"]),
            model_name=str(row["model_name"]),
            scene_name=str(row["scene_name"]),
            view=str(row["view"]),
            output_path=str(row["output_path"]),
            status=str(row["status"]),
            error_message=str(row["error_message"]),
            created_at=row.get("created_at"),
            finished_at=row.get("finished_at"),
        )

    @staticmethod
    def _json_list(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value]
        return [str(item) for item in json.loads(str(value))]
