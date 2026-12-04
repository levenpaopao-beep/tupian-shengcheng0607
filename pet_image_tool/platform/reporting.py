from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any


ESTIMATED_IMAGE_PRICE_CENTS = 22


class ReportingService:
    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def account_consumption_summary(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        user_id: int | None = None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, int]]:
        if self._uses_fake_storage():
            return self._fake_account_consumption_summary(start_date, end_date, user_id, user_ids)
        if user_ids is not None and not user_ids:
            return []

        where_parts = []
        params: list[object] = []
        if user_id is not None:
            where_parts.append("generation_plans.user_id = %s")
            params.append(user_id)
        elif user_ids is not None:
            where_parts.append("generation_plans.user_id = ANY(%s)")
            params.append([int(item) for item in user_ids])
        if start_date is not None:
            where_parts.append("generation_plans.created_at::date >= %s")
            params.append(start_date)
        if end_date is not None:
            where_parts.append("generation_plans.created_at::date <= %s")
            params.append(end_date)
        where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        rows = self.connection.execute(
            f"""
            SELECT
                generation_plans.user_id,
                COUNT(*) AS plan_count,
                COALESCE(SUM(generation_plans.estimated_image_count), 0) AS submitted_image_count,
                COALESCE(SUM(generation_plans.success_image_count), 0) AS success_image_count,
                COALESCE(SUM(generation_plans.failed_image_count), 0) AS failed_image_count,
                COALESCE(SUM(
                    GREATEST(
                        generation_plans.estimated_image_count
                        - generation_plans.success_image_count
                        - generation_plans.failed_image_count,
                        0
                    )
                ), 0) AS pending_image_count,
                COALESCE(SUM(generation_plans.final_amount_cents), 0) AS final_amount_cents,
                COALESCE(SUM(generation_plans.reserved_amount_cents), 0) AS reserved_amount_cents
            FROM generation_plans
            {where_clause}
            GROUP BY generation_plans.user_id
            ORDER BY submitted_image_count DESC, generation_plans.user_id
            """,
            tuple(params),
        ).fetchall()
        self._close_read_transaction()
        return [self._consumption_report_row(row) for row in rows]

    def daily_account_summary(
        self,
        date_text: str | None = None,
        user_id: int | None = None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, int]]:
        if self._uses_fake_storage():
            return self._fake_daily_account_summary(date_text, user_id, user_ids)
        if user_ids is not None and not user_ids:
            return []

        where_parts = []
        params: list[object] = []
        if user_id is not None:
            where_parts.append("generation_plans.user_id = %s")
            params.append(user_id)
        elif user_ids is not None:
            where_parts.append("generation_plans.user_id = ANY(%s)")
            params.append([int(item) for item in user_ids])
        if date_text is not None:
            where_parts.append("COALESCE(generation_records.created_at, generation_plans.created_at)::date = %s")
            params.append(date_text)
        where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        rows = self.connection.execute(
            f"""
            WITH plan_rows AS (
                SELECT
                    generation_plans.user_id,
                    generation_plans.id,
                    generation_plans.status,
                    generation_plans.unit_price_cents,
                    generation_plans.reserved_amount_cents,
                    COUNT(generation_records.id) AS record_count,
                    COALESCE(SUM(CASE WHEN generation_records.status = 'success' THEN 1 ELSE 0 END), 0) AS success_image_count,
                    COALESCE(SUM(CASE WHEN generation_records.status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_image_count
                FROM generation_plans
                LEFT JOIN generation_records ON generation_records.plan_id = generation_plans.id
                {where_clause}
                GROUP BY generation_plans.user_id,
                         generation_plans.id,
                         generation_plans.status,
                         generation_plans.unit_price_cents,
                         generation_plans.reserved_amount_cents
            )
            SELECT
                plan_rows.user_id,
                COUNT(DISTINCT generation_plans.id) AS plan_count,
                COALESCE(SUM(plan_rows.record_count), 0) AS record_count,
                COALESCE(SUM(plan_rows.success_image_count), 0) AS success_image_count,
                COALESCE(SUM(plan_rows.failed_image_count), 0) AS failed_image_count,
                COALESCE(SUM(plan_rows.success_image_count * plan_rows.unit_price_cents), 0) AS final_amount_cents,
                COALESCE(SUM(plan_rows.failed_image_count * plan_rows.unit_price_cents), 0) AS refund_amount_cents,
                COALESCE(SUM(plan_rows.reserved_amount_cents), 0) AS reserved_amount_cents,
                COALESCE(SUM(CASE WHEN plan_rows.status <> 'completed' THEN plan_rows.reserved_amount_cents ELSE 0 END), 0) AS pending_reserved_amount_cents
            FROM plan_rows
            LEFT JOIN generation_plans ON generation_plans.id = plan_rows.id
            GROUP BY plan_rows.user_id
            ORDER BY plan_rows.user_id
            """,
            tuple(params),
        ).fetchall()
        self._close_read_transaction()
        return [self._int_report_row(row) for row in rows]

    def ledger_for_user(self, user_id: int, date_text: str | None = None) -> list[dict[str, Any]]:
        if self._uses_fake_storage():
            entries = [
                (index, entry)
                for index, entry in enumerate(getattr(self.connection, "ledger", []))
                if int(self._field(entry, "user_id")) == user_id
                and (date_text is None or self._date_text(self._field(entry, "created_at")) == date_text)
            ]
            return [
                dict(entry)
                for _, entry in sorted(
                    entries,
                    key=lambda indexed_entry: self._ledger_sort_key(indexed_entry[0], indexed_entry[1]),
                )
            ]

        rows = self.connection.execute(
            """
            SELECT *
            FROM billing_ledger
            WHERE user_id = %s
            {date_filter}
            ORDER BY created_at, id
            """.format(date_filter="AND created_at::date = %s" if date_text is not None else ""),
            (user_id, date_text) if date_text is not None else (user_id,),
        ).fetchall()
        self._close_read_transaction()
        return [
            dict(row)
            for row in rows
        ]

    def model_scene_style_summary(
        self,
        user_id: int | None = None,
        date_text: str | None = None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, Any]]:
        if self._uses_fake_storage():
            return self._fake_model_scene_style_summary(user_id, date_text, user_ids)
        if user_ids is not None and not user_ids:
            return []

        where_parts = []
        params: list[object] = []
        if user_id is not None:
            where_parts.append("generation_records.user_id = %s")
            params.append(user_id)
        elif user_ids is not None:
            where_parts.append("generation_records.user_id = ANY(%s)")
            params.append([int(item) for item in user_ids])
        if date_text is not None:
            where_parts.append("generation_records.created_at::date = %s")
            params.append(date_text)
        where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        rows = self.connection.execute(
            f"""
            SELECT
                generation_records.user_id,
                generation_records.product_name,
                generation_records.style_name,
                generation_records.model_name,
                generation_records.scene_name,
                generation_records.view,
                COUNT(*) AS record_count,
                COALESCE(SUM(CASE WHEN generation_records.status = 'success' THEN 1 ELSE 0 END), 0) AS success_image_count,
                COALESCE(SUM(CASE WHEN generation_records.status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_image_count,
                MIN(generation_records.created_at) AS first_generated_at,
                MAX(COALESCE(generation_records.finished_at, generation_records.created_at)) AS last_generated_at,
                GREATEST(
                    EXTRACT(EPOCH FROM (
                        MAX(COALESCE(generation_records.finished_at, generation_records.created_at)) - MIN(generation_records.created_at)
                    )) * 1000,
                    0
                )::BIGINT AS generation_duration_ms,
                COALESCE(SUM(CASE WHEN generation_records.status = 'success' THEN generation_plans.unit_price_cents ELSE 0 END), 0) AS final_amount_cents
            FROM generation_records
            LEFT JOIN generation_plans
                ON generation_plans.id = generation_records.plan_id
               AND generation_plans.user_id = generation_records.user_id
            {where_clause}
            GROUP BY generation_records.user_id,
                     generation_records.product_name,
                     generation_records.style_name,
                     generation_records.model_name,
                     generation_records.scene_name,
                     generation_records.view
            ORDER BY record_count DESC,
                     generation_records.user_id,
                     generation_records.product_name,
                     generation_records.style_name,
                     generation_records.model_name,
                     generation_records.scene_name,
                     generation_records.view
            """,
            tuple(params),
        ).fetchall()
        self._close_read_transaction()
        return [
            {
                "user_id": int(row["user_id"]),
                "product_name": str(row["product_name"]),
                "style_name": str(row["style_name"]),
                "model_name": str(row["model_name"]),
                "scene_name": str(row["scene_name"]),
                "view": str(row["view"] or ""),
                "record_count": int(row["record_count"]),
                "success_image_count": int(row["success_image_count"]),
                "failed_image_count": int(row["failed_image_count"]),
                "first_generated_at": self._time_text(row.get("first_generated_at")),
                "last_generated_at": self._time_text(row.get("last_generated_at")),
                "generation_duration_ms": int(row["generation_duration_ms"]),
                "final_amount_cents": int(row["final_amount_cents"]),
            }
            for row in rows
        ]

    def _fake_daily_account_summary(
        self,
        date_text: str | None,
        user_id: int | None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, int]]:
        records = list(getattr(self.connection, "records", []))
        if records:
            return self._fake_daily_account_summary_from_records(records, date_text, user_id, user_ids)

        summaries: dict[int, dict[str, int]] = {}
        scoped_user_ids = {int(item) for item in user_ids} if user_ids is not None else None
        for plan in getattr(self.connection, "plans", {}).values():
            plan_user_id = int(self._field(plan, "user_id"))
            if user_id is not None and plan_user_id != user_id:
                continue
            if user_id is None and scoped_user_ids is not None and plan_user_id not in scoped_user_ids:
                continue
            if date_text is not None and self._date_text(self._field(plan, "created_at")) != date_text:
                continue

            summary = summaries.setdefault(
                plan_user_id,
                {
                    "user_id": plan_user_id,
                    "success_image_count": 0,
                    "failed_image_count": 0,
                    "record_count": 0,
                    "final_amount_cents": 0,
                    "refund_amount_cents": 0,
                    "reserved_amount_cents": 0,
                    "pending_reserved_amount_cents": 0,
                    "plan_count": 0,
                },
            )
            summary["record_count"] += int(self._field(plan, "estimated_image_count", 0))
            summary["success_image_count"] += int(self._field(plan, "success_image_count", 0))
            summary["failed_image_count"] += int(self._field(plan, "failed_image_count", 0))
            summary["final_amount_cents"] += int(self._field(plan, "final_amount_cents", 0))
            summary["refund_amount_cents"] += int(self._field(plan, "refund_amount_cents", 0))
            reserved_amount_cents = int(self._field(plan, "reserved_amount_cents", 0))
            summary["reserved_amount_cents"] += reserved_amount_cents
            if str(self._field(plan, "status", "")) != "completed":
                summary["pending_reserved_amount_cents"] += reserved_amount_cents
            summary["plan_count"] += 1

        return [summaries[user_id] for user_id in sorted(summaries)]

    def _fake_account_consumption_summary(
        self,
        start_date: str | None,
        end_date: str | None,
        user_id: int | None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, int]]:
        scoped_user_ids = {int(item) for item in user_ids} if user_ids is not None else None
        summaries: dict[int, dict[str, int]] = {}
        for plan in getattr(self.connection, "plans", {}).values():
            plan_user_id = int(self._field(plan, "user_id"))
            if user_id is not None and plan_user_id != user_id:
                continue
            if user_id is None and scoped_user_ids is not None and plan_user_id not in scoped_user_ids:
                continue
            plan_date = self._date_text(self._field(plan, "created_at"))
            if not self._date_in_range(plan_date, start_date, end_date):
                continue
            estimated = int(self._field(plan, "estimated_image_count", 0))
            success = int(self._field(plan, "success_image_count", 0))
            failed = int(self._field(plan, "failed_image_count", 0))
            summary = summaries.setdefault(
                plan_user_id,
                {
                    "user_id": plan_user_id,
                    "plan_count": 0,
                    "submitted_image_count": 0,
                    "success_image_count": 0,
                    "failed_image_count": 0,
                    "pending_image_count": 0,
                    "abnormal_image_count": 0,
                    "duplicate_image_count": 0,
                    "estimated_amount_cents": 0,
                    "final_amount_cents": 0,
                    "reserved_amount_cents": 0,
                },
            )
            summary["plan_count"] += 1
            summary["submitted_image_count"] += estimated
            summary["success_image_count"] += success
            summary["failed_image_count"] += failed
            summary["pending_image_count"] += max(estimated - success - failed, 0)
            summary["estimated_amount_cents"] += estimated * ESTIMATED_IMAGE_PRICE_CENTS
            summary["final_amount_cents"] += int(self._field(plan, "final_amount_cents", 0))
            summary["reserved_amount_cents"] += int(self._field(plan, "reserved_amount_cents", 0))
        for summary in summaries.values():
            summary["abnormal_image_count"] = int(summary["failed_image_count"]) + int(summary["pending_image_count"])
        return sorted(
            summaries.values(),
            key=lambda row: (-int(row["submitted_image_count"]), int(row["user_id"])),
        )

    def _close_read_transaction(self) -> None:
        rollback = getattr(self.connection, "rollback", None)
        if callable(rollback):
            rollback()

    def _fake_daily_account_summary_from_records(
        self,
        records: list[Any],
        date_text: str | None,
        user_id: int | None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, int]]:
        summaries: dict[int, dict[str, Any]] = {}
        plans = getattr(self.connection, "plans", {})
        scoped_user_ids = {int(item) for item in user_ids} if user_ids is not None else None
        all_record_plan_ids = {int(self._field(record, "plan_id", 0)) for record in records}
        for record in records:
            record_user_id = int(self._field(record, "user_id"))
            if user_id is not None and record_user_id != user_id:
                continue
            if user_id is None and scoped_user_ids is not None and record_user_id not in scoped_user_ids:
                continue
            if date_text is not None and self._date_text(self._field(record, "created_at")) != date_text:
                continue
            plan_id = int(self._field(record, "plan_id", 0))
            plan = plans.get(plan_id) if isinstance(plans, dict) else None
            unit_price_cents = int(self._field(plan, "unit_price_cents", 0))
            summary = summaries.setdefault(
                record_user_id,
                {
                    "user_id": record_user_id,
                    "success_image_count": 0,
                    "failed_image_count": 0,
                    "record_count": 0,
                    "final_amount_cents": 0,
                    "refund_amount_cents": 0,
                    "reserved_amount_cents": 0,
                    "pending_reserved_amount_cents": 0,
                    "plan_ids": set(),
                },
            )
            summary["record_count"] += 1
            if plan_id not in summary["plan_ids"]:
                reserved_amount_cents = int(self._field(plan, "reserved_amount_cents", 0))
                summary["reserved_amount_cents"] += reserved_amount_cents
                if str(self._field(plan, "status", "")) != "completed":
                    summary["pending_reserved_amount_cents"] += reserved_amount_cents
                summary["plan_ids"].add(plan_id)
            status = str(self._field(record, "status", ""))
            if status == "success":
                summary["success_image_count"] += 1
                summary["final_amount_cents"] += unit_price_cents
            elif status == "failed":
                summary["failed_image_count"] += 1
                summary["refund_amount_cents"] += unit_price_cents

        if isinstance(plans, dict):
            for plan_id, plan in plans.items():
                plan_id = int(self._field(plan, "id", plan_id))
                if plan_id in all_record_plan_ids:
                    continue
                plan_user_id = int(self._field(plan, "user_id"))
                if user_id is not None and plan_user_id != user_id:
                    continue
                if user_id is None and scoped_user_ids is not None and plan_user_id not in scoped_user_ids:
                    continue
                if date_text is not None and self._date_text(self._field(plan, "created_at")) != date_text:
                    continue
                summary = summaries.setdefault(
                    plan_user_id,
                    {
                        "user_id": plan_user_id,
                        "success_image_count": 0,
                        "failed_image_count": 0,
                        "record_count": 0,
                        "final_amount_cents": 0,
                        "refund_amount_cents": 0,
                        "reserved_amount_cents": 0,
                        "pending_reserved_amount_cents": 0,
                        "plan_ids": set(),
                    },
                )
                reserved_amount_cents = int(self._field(plan, "reserved_amount_cents", 0))
                summary["reserved_amount_cents"] += reserved_amount_cents
                if str(self._field(plan, "status", "")) != "completed":
                    summary["pending_reserved_amount_cents"] += reserved_amount_cents
                summary["plan_ids"].add(plan_id)

        return [
            {
                "user_id": user_id,
                "record_count": int(summary["record_count"]),
                "success_image_count": int(summary["success_image_count"]),
                "failed_image_count": int(summary["failed_image_count"]),
                "final_amount_cents": int(summary["final_amount_cents"]),
                "refund_amount_cents": int(summary["refund_amount_cents"]),
                "reserved_amount_cents": int(summary["reserved_amount_cents"]),
                "pending_reserved_amount_cents": int(summary["pending_reserved_amount_cents"]),
                "plan_count": len(summary["plan_ids"]),
            }
            for user_id, summary in sorted(summaries.items())
        ]

    def _fake_model_scene_style_summary(
        self,
        user_id: int | None,
        date_text: str | None,
        user_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict[str, Any]]:
        counts: defaultdict[tuple[int, str, str, str, str, str], dict[str, Any]] = defaultdict(
            lambda: {
                "record_count": 0,
                "success_image_count": 0,
                "failed_image_count": 0,
                "final_amount_cents": 0,
                "first_generated_at": None,
                "last_generated_at": None,
            }
        )
        plans = getattr(self.connection, "plans", {})
        scoped_user_ids = {int(item) for item in user_ids} if user_ids is not None else None
        for record in getattr(self.connection, "records", []):
            record_user_id = int(self._field(record, "user_id"))
            if user_id is not None and record_user_id != user_id:
                continue
            if user_id is None and scoped_user_ids is not None and record_user_id not in scoped_user_ids:
                continue
            plan = plans.get(int(self._field(record, "plan_id", 0))) if isinstance(plans, dict) else None
            if date_text is not None and self._date_text(self._field(record, "created_at")) != date_text:
                continue
            key = (
                record_user_id,
                str(self._field(record, "product_name", "")),
                str(self._field(record, "style_name", "")),
                str(self._field(record, "model_name", "")),
                str(self._field(record, "scene_name", "")),
                str(self._field(record, "view", "")),
            )
            summary = counts[key]
            summary["record_count"] += 1
            status = str(self._field(record, "status", ""))
            if status == "success":
                summary["success_image_count"] += 1
            elif status == "failed":
                summary["failed_image_count"] += 1
            generated_at = self._field(record, "created_at")
            finished_at = self._field(record, "finished_at") or generated_at
            summary["first_generated_at"] = self._min_time(summary["first_generated_at"], generated_at)
            summary["last_generated_at"] = self._max_time(summary["last_generated_at"], finished_at)
            if status == "success" and plan is not None:
                summary["final_amount_cents"] += int(self._field(plan, "unit_price_cents", 0))

        rows = [
            {
                "user_id": user_id,
                "product_name": product_name,
                "style_name": style_name,
                "model_name": model_name,
                "scene_name": scene_name,
                "view": view,
                "record_count": summary["record_count"],
                "success_image_count": summary["success_image_count"],
                "failed_image_count": summary["failed_image_count"],
                "first_generated_at": self._time_text(summary["first_generated_at"]),
                "last_generated_at": self._time_text(summary["last_generated_at"]),
                "generation_duration_ms": self._duration_ms(summary["first_generated_at"], summary["last_generated_at"]),
                "final_amount_cents": summary["final_amount_cents"],
            }
            for (user_id, product_name, style_name, model_name, scene_name, view), summary in counts.items()
        ]
        return sorted(
            rows,
            key=lambda row: (
                -int(row["record_count"]),
                int(row["user_id"]),
                str(row["product_name"]),
                str(row["style_name"]),
                str(row["model_name"]),
                str(row["scene_name"]),
                str(row["view"]),
            ),
        )

    def _uses_fake_storage(self) -> bool:
        return not hasattr(self.connection, "execute")

    @staticmethod
    def _field(record: Any, name: str, default: Any = None) -> Any:
        if isinstance(record, dict):
            return record.get(name, default)
        return getattr(record, name, default)

    @staticmethod
    def _date_text(value: Any) -> str | None:
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if value is None:
            return None
        return str(value)[:10]

    @classmethod
    def _date_in_range(cls, value: str | None, start_date: str | None, end_date: str | None) -> bool:
        if value is None:
            return start_date is None and end_date is None
        if start_date is not None and value < start_date:
            return False
        if end_date is not None and value > end_date:
            return False
        return True

    @classmethod
    def _ledger_sort_key(cls, index: int, entry: Any) -> tuple[object, ...]:
        return (
            cls._sortable_field(cls._field(entry, "created_at")),
            cls._sortable_field(cls._field(entry, "id")),
            index,
        )

    @staticmethod
    def _sortable_field(value: Any) -> tuple[int, str]:
        if value is None:
            return (1, "")
        if isinstance(value, datetime):
            return (0, value.isoformat())
        if isinstance(value, date):
            return (0, value.isoformat())
        return (0, str(value))

    @classmethod
    def _min_time(cls, current: Any, candidate: Any) -> Any:
        if candidate is None:
            return current
        if current is None:
            return candidate
        return candidate if cls._sortable_field(candidate) < cls._sortable_field(current) else current

    @classmethod
    def _max_time(cls, current: Any, candidate: Any) -> Any:
        if candidate is None:
            return current
        if current is None:
            return candidate
        return candidate if cls._sortable_field(candidate) > cls._sortable_field(current) else current

    @staticmethod
    def _duration_ms(start: Any, end: Any) -> int:
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            return 0
        return max(int((end - start).total_seconds() * 1000), 0)

    @staticmethod
    def _time_text(value: Any) -> str:
        if value is None:
            return ""
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)

    @staticmethod
    def _int_report_row(row: dict[str, Any]) -> dict[str, int]:
        return {
            "user_id": int(row["user_id"]),
            "record_count": int(row["record_count"]),
            "success_image_count": int(row["success_image_count"]),
            "failed_image_count": int(row["failed_image_count"]),
            "final_amount_cents": int(row["final_amount_cents"]),
            "refund_amount_cents": int(row["refund_amount_cents"]),
            "reserved_amount_cents": int(row["reserved_amount_cents"]),
            "pending_reserved_amount_cents": int(row["pending_reserved_amount_cents"]),
            "plan_count": int(row["plan_count"]),
        }

    @staticmethod
    def _consumption_report_row(row: dict[str, Any]) -> dict[str, int]:
        submitted = int(row["submitted_image_count"])
        success = int(row["success_image_count"])
        failed = int(row["failed_image_count"])
        pending = int(row["pending_image_count"])
        return {
            "user_id": int(row["user_id"]),
            "plan_count": int(row["plan_count"]),
            "submitted_image_count": submitted,
            "success_image_count": success,
            "failed_image_count": failed,
            "pending_image_count": pending,
            "abnormal_image_count": failed + pending,
            "duplicate_image_count": int(row.get("duplicate_image_count", 0) or 0),
            "estimated_amount_cents": submitted * ESTIMATED_IMAGE_PRICE_CENTS,
            "final_amount_cents": int(row["final_amount_cents"]),
            "reserved_amount_cents": int(row["reserved_amount_cents"]),
        }
