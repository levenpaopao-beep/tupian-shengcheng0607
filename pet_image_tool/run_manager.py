from __future__ import annotations

import sqlite3
from pathlib import Path

from .models import BatchRunSummary, RenderJob


class RunManager:
    def run_batch(self, jobs: list[RenderJob], adapter, workflow_template_path: Path, log_root: Path) -> BatchRunSummary:
        log_root.mkdir(parents=True, exist_ok=True)
        db_path = log_root / "runs.sqlite3"
        self._ensure_schema(db_path)
        succeeded = 0
        failed = 0
        for job in jobs:
            attempts = 0
            result = None
            while attempts < 2:
                attempts += 1
                result = adapter.run(job, workflow_template_path)
                if result.status == "success":
                    succeeded += 1
                    self._record(db_path, job, result.status, attempts, "")
                    break
            if result and result.status != "success":
                failed += 1
                self._record(db_path, job, result.status, attempts, result.error_message)
        return BatchRunSummary(total=len(jobs), succeeded=succeeded, failed=failed, log_path=db_path)

    @staticmethod
    def _ensure_schema(db_path: Path) -> None:
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS run_logs (
                    job_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    scene_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    error_message TEXT NOT NULL
                )
                """
            )
            connection.commit()
        finally:
            connection.close()

    @staticmethod
    def _record(db_path: Path, job: RenderJob, status: str, attempts: int, error_message: str) -> None:
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                """
                INSERT OR REPLACE INTO run_logs (job_id, product_id, scene_id, status, attempts, error_message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job.job_id, job.product_id, job.scene_id, status, attempts, error_message),
            )
            connection.commit()
        finally:
            connection.close()
