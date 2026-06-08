from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

from .comfyui import check_comfyui_endpoint
from .models import BatchRunSummary, RenderJob
from .workflow_requirements import production_requirement_issues


class RunManager:
    def run_batch(
        self,
        jobs: list[RenderJob],
        adapter,
        workflow_template_path: Path,
        log_root: Path,
        should_stop: Callable[[], bool] | None = None,
    ) -> BatchRunSummary:
        log_root.mkdir(parents=True, exist_ok=True)
        db_path = log_root / "runs.sqlite3"
        self._ensure_schema(db_path)
        preflight_error = self._preflight(workflow_template_path)
        if preflight_error:
            for job in jobs:
                job.locked_params["workflow_template_path"] = str(workflow_template_path)
                self._record(db_path, job, "failed", 0, preflight_error)
            return BatchRunSummary(total=len(jobs), succeeded=0, failed=len(jobs), log_path=db_path)
        succeeded = 0
        failed = 0
        for job in jobs:
            if should_stop is not None and should_stop():
                failed += 1
                job.locked_params["workflow_template_path"] = str(workflow_template_path)
                self._record(db_path, job, "failed", 0, "STOP_REQUESTED")
                continue
            job.locked_params["workflow_template_path"] = str(workflow_template_path)
            attempts = 0
            result = None
            while attempts < 2:
                if should_stop is not None and should_stop():
                    break
                attempts += 1
                result = adapter.run(job, workflow_template_path)
                if result.status == "success":
                    succeeded += 1
                    self._record(db_path, job, result.status, attempts, "")
                    break
            if should_stop is not None and should_stop() and (result is None or result.status != "success"):
                failed += 1
                self._record(db_path, job, "failed", attempts, "STOP_REQUESTED")
                continue
            if result and result.status != "success":
                failed += 1
                self._record(db_path, job, result.status, attempts, result.error_message)
        return BatchRunSummary(total=len(jobs), succeeded=succeeded, failed=failed, log_path=db_path)

    @staticmethod
    def _preflight(workflow_template_path: Path) -> str:
        requirement_issues = production_requirement_issues(workflow_template_path)
        if requirement_issues:
            return "; ".join(f"{issue.code}: {issue.message}" for issue in requirement_issues)
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        if workflow.get("engine_mode") == "openai_image_edit":
            if workflow.get("api_key") or os.environ.get("OPENAI_API_KEY"):
                return ""
            return "OpenAI Image preflight failed: OPENAI_API_KEY is not set"
        if workflow.get("engine_mode") != "comfyui_http":
            return ""
        endpoint = str(workflow.get("endpoint", "http://127.0.0.1:8188/prompt"))
        base_url = endpoint.rsplit("/", 1)[0]
        health = check_comfyui_endpoint(base_url)
        if health.ok:
            return ""
        return f"ComfyUI preflight failed: {health.message}"

    @staticmethod
    def _ensure_schema(db_path: Path) -> None:
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS run_logs (
                    job_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    product_name TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    subcategory TEXT NOT NULL DEFAULT '',
                    scene_id TEXT NOT NULL,
                    model_id TEXT NOT NULL DEFAULT '',
                    model_breed TEXT NOT NULL DEFAULT '',
                    view TEXT NOT NULL DEFAULT '',
                    output_path TEXT NOT NULL DEFAULT '',
                    input_root TEXT NOT NULL DEFAULT '',
                    workflow_template_path TEXT NOT NULL DEFAULT '',
                    selection_mode TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    error_message TEXT NOT NULL
                )
                """
            )
            for column_name in [
                "product_name",
                "category",
                "subcategory",
                "model_id",
                "model_breed",
                "view",
                "output_path",
                "input_root",
                "workflow_template_path",
                "selection_mode",
            ]:
                RunManager._ensure_column(connection, column_name)
            connection.commit()
        finally:
            connection.close()

    @classmethod
    def _ensure_column(cls, connection: sqlite3.Connection, column_name: str) -> None:
        existing = {row[1] for row in connection.execute("PRAGMA table_info(run_logs)").fetchall()}
        if column_name in existing:
            return
        connection.execute(f"ALTER TABLE run_logs ADD COLUMN {column_name} TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _record(db_path: Path, job: RenderJob, status: str, attempts: int, error_message: str) -> None:
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                """
                INSERT OR REPLACE INTO run_logs (
                    job_id, product_id, product_name, category, subcategory, scene_id,
                    model_id, model_breed, view, output_path, input_root, workflow_template_path,
                    selection_mode, status, attempts, error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.job_id,
                    job.product_id,
                    job.product_name,
                    job.category,
                    job.subcategory,
                    job.scene_id,
                    job.model_id,
                    job.model_breed,
                    job.view,
                    str(job.output_path),
                    str(job.input_images["product_front"].parent),
                    str(job.locked_params.get("workflow_template_path", "")),
                    str(job.locked_params.get("selection_mode", "")),
                    status,
                    attempts,
                    error_message,
                ),
            )
            connection.commit()
        finally:
            connection.close()
