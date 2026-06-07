from __future__ import annotations

import csv
import json
import os
import sqlite3
from pathlib import Path

from PIL import Image

from .asset_registry import AssetRegistry
from .batch import discover_product_inputs
from .bootstrap import bootstrap_workspace
from .comfyui import check_comfyui_endpoint
from .models import (
    AppConfig,
    AssetPromptLibraryBuildResult,
    BatchPreflightReport,
    BatchProductRunSummary,
    BatchRunSummary,
    OutputAuditItem,
    OutputAuditReport,
    PreflightIssue,
    PreflightReport,
    ProductBatchItemSummary,
    ReadinessReport,
    ReviewRegenerationPlan,
    ReviewRegenerationPlanItem,
    RenderSelection,
    SelectionOptions,
)
from .planner import JobPlanner
from .prepare import PreparedInputBundle, prepare_product_folder
from .product_catalog import ProductCatalog
from .rule_loader import RuleLoader
from .run_manager import RunManager
from .model_presets import ModelPresetStore
from .scene_presets import ScenePresetStore, import_recommended_scenes
from .workflow import WorkflowAdapter


class PipelineService:
    def __init__(self) -> None:
        self.rule_loader = RuleLoader()
        self.catalog = ProductCatalog()
        self.registry = AssetRegistry()
        self.planner = JobPlanner()
        self.run_manager = RunManager()

    def preload(self, config: AppConfig, input_root: Path):
        rules = self.rule_loader.load(config.general_rules_path, config.pipeline_rules_path)
        assets = self.registry.build_index(config.model_library_path, config.scene_library_path, input_root)
        return rules, assets

    def plan_jobs(self, config: AppConfig, input_root: Path, product_ref: str, selection: RenderSelection | None = None):
        rules, assets = self.preload(config, input_root)
        product = self.resolve_product(config, product_ref)
        jobs = self._plan_with_preloaded(config, product, rules, assets, selection=selection)
        self._attach_prompt_fragments(config, jobs)
        return jobs

    def _plan_with_preloaded(self, config: AppConfig, product, rules, assets, selection: RenderSelection | None = None):
        return self.planner.plan(
            product,
            rules,
            assets,
            config.output_root,
            selection=selection,
            views=self._load_workflow_views(config.workflow_template_path),
        )

    def run(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        adapter: WorkflowAdapter | None = None,
        selection: RenderSelection | None = None,
        max_jobs: int | None = None,
    ) -> BatchRunSummary:
        jobs = self.plan_jobs(config, input_root, product_ref, selection=selection)
        if max_jobs is not None:
            jobs = jobs[:max_jobs]
        return self.run_manager.run_batch(jobs, adapter or WorkflowAdapter(), config.workflow_template_path, config.log_root)

    def preflight(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        selection: RenderSelection | None = None,
        max_jobs: int | None = None,
    ) -> PreflightReport:
        issues: list[PreflightIssue] = []
        jobs = []
        try:
            jobs = self.plan_jobs(config, input_root, product_ref, selection=selection)
            if max_jobs is not None:
                jobs = jobs[:max_jobs]
        except Exception as exc:  # noqa: BLE001
            issues.append(PreflightIssue(code="PLANNING_ERROR", message=str(exc)))

        engine_issue = self._preflight_engine_issue(config.workflow_template_path)
        if engine_issue:
            issues.append(engine_issue)

        return PreflightReport(
            product_ref=product_ref,
            input_root=input_root,
            passed=not issues,
            job_count=len(jobs),
            views=sorted({job.view for job in jobs}),
            scenes=sorted({job.scene_id for job in jobs}),
            model_breeds=sorted({job.model_breed for job in jobs}),
            issues=issues,
        )

    def resolve_product(self, config: AppConfig, product_ref: str):
        try:
            return self.catalog.get(config.product_data_path, product_ref)
        except KeyError:
            return self.catalog.find_by_name(config.product_data_path, product_ref)

    def prepare_inputs(self, raw_product_dir: Path, prepared_root: Path) -> PreparedInputBundle:
        return prepare_product_folder(raw_product_dir, prepared_root)

    def bootstrap_workspace(self, project_root: Path, config_path: Path):
        return bootstrap_workspace(project_root, config_path)

    def preflight_batch(self, config: AppConfig, batch_root: Path, selection: RenderSelection | None = None) -> BatchPreflightReport:
        reports = [self.preflight(config, bundle.input_root, bundle.product_name, selection=selection) for bundle in discover_product_inputs(batch_root)]
        passed = sum(1 for report in reports if report.passed)
        return BatchPreflightReport(total=len(reports), passed=passed, failed=len(reports) - passed, reports=reports)

    def readiness_check(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        selection: RenderSelection | None = None,
    ) -> ReadinessReport:
        issues: list[PreflightIssue] = []
        engine_mode = ""
        if config.workflow_template_path.exists():
            try:
                engine_mode = str(json.loads(config.workflow_template_path.read_text(encoding="utf-8")).get("engine_mode", ""))
            except Exception as exc:  # noqa: BLE001
                issues.append(PreflightIssue(code="WORKFLOW_INVALID", message=str(exc)))
        else:
            issues.append(PreflightIssue(code="WORKFLOW_MISSING", message=f"工作流模板不存在: {config.workflow_template_path}"))

        model_asset_count = 0
        scene_asset_count = 0
        try:
            assets = self.registry.build_index(config.model_library_path, config.scene_library_path, input_root)
            model_asset_count = sum(len(items) for items in assets.models_by_breed.values())
            scene_asset_count = len(assets.scenes_by_name)
        except Exception as exc:  # noqa: BLE001
            issues.append(PreflightIssue(code="ASSET_OR_INPUT_ERROR", message=str(exc)))

        preflight_report = self.preflight(config, input_root, product_ref, selection=selection)
        issues.extend(preflight_report.issues)
        return ReadinessReport(
            ready=not issues,
            engine_mode=engine_mode,
            workflow_template_path=config.workflow_template_path,
            input_root=input_root,
            product_ref=product_ref,
            job_count=preflight_report.job_count,
            model_asset_count=model_asset_count,
            scene_asset_count=scene_asset_count,
            issues=issues,
        )

    def list_selection_options(self, config: AppConfig, input_root: Path) -> SelectionOptions:
        _rules, assets = self.preload(config, input_root)
        return SelectionOptions(
            model_breeds=sorted(assets.models_by_breed),
            scenes=sorted(assets.scenes_by_name),
        )

    def import_scene_presets(self, config: AppConfig, source_root: Path):
        return import_recommended_scenes(
            source_root=source_root,
            scene_root=config.scene_library_path,
            rules_path=config.general_rules_path,
        )

    def create_scene_preset(
        self,
        config: AppConfig,
        scene_name: str,
        category: str,
        note: str,
        image_paths: list[Path],
        default_model_breed: str = "",
    ):
        return ScenePresetStore().create_from_reference(
            scene_root=config.scene_library_path,
            scene_name=scene_name,
            category=category,
            note=note,
            image_paths=image_paths,
            default_model_breed=default_model_breed,
        )

    def delete_scene_preset(self, config: AppConfig, scene_name: str) -> bool:
        return ScenePresetStore().delete(config.scene_library_path, scene_name)

    def create_model_preset(
        self,
        config: AppConfig,
        model_name: str,
        species: str,
        breed: str,
        note: str,
        reference_image: Path,
    ):
        return ModelPresetStore().save(
            model_root=config.model_library_path,
            model_name=model_name,
            species=species,
            breed=breed,
            note=note,
            reference_image=reference_image,
        )

    def delete_model_preset(self, config: AppConfig, model_name: str) -> bool:
        return ModelPresetStore().delete(config.model_library_path, model_name)

    def build_asset_prompt_libraries(self, config: AppConfig) -> AssetPromptLibraryBuildResult:
        model_library_path = config.model_library_path / "模特风格解析库.json"
        scene_library_path = config.scene_library_path / "场景风格解析库.json"
        model_payload = self._read_library_payload(model_library_path, "models")
        scene_payload = self._read_library_payload(scene_library_path, "scenes")

        models_added = 0
        for asset in self.registry.scan_models(config.model_library_path):
            if asset.model_id in model_payload:
                continue
            model_payload[asset.model_id] = self._default_model_prompt_entry(asset)
            models_added += 1

        scenes_added = 0
        for asset in self.registry.scan_scenes(config.scene_library_path):
            if asset.scene_id in scene_payload:
                continue
            scene_payload[asset.scene_id] = self._default_scene_prompt_entry(asset)
            scenes_added += 1

        model_library_path.write_text(
            json.dumps({"models": model_payload}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        scene_library_path.write_text(
            json.dumps({"scenes": scene_payload}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return AssetPromptLibraryBuildResult(
            model_library_path=model_library_path,
            scene_library_path=scene_library_path,
            models_total=len(model_payload),
            scenes_total=len(scene_payload),
            models_added=models_added,
            scenes_added=scenes_added,
        )

    def audit_outputs(
        self,
        config: AppConfig,
        min_width: int = 512,
        min_height: int = 512,
        min_product_similarity: float = 0.0,
        view_classifier=None,
    ) -> OutputAuditReport:
        db_path = config.log_root / "runs.sqlite3"
        manifest_path = config.log_root / "review_manifest.json"
        items = self._load_audit_items(
            db_path,
            min_width=min_width,
            min_height=min_height,
            min_product_similarity=min_product_similarity,
            view_classifier=view_classifier,
        )
        ready = sum(1 for item in items if item.review_status == "pending_review")
        needs_regeneration = len(items) - ready
        return OutputAuditReport(
            passed=needs_regeneration == 0,
            total=len(items),
            ready_for_review=ready,
            needs_regeneration=needs_regeneration,
            manifest_path=manifest_path,
            items=items,
        )

    def write_review_manifest(self, config: AppConfig, report: OutputAuditReport) -> Path:
        report.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        items = [
            {
                "job_id": item.job_id,
                "product_name": item.product_name,
                "scene_id": item.scene_id,
                "model_breed": item.model_breed,
                "view": item.view,
                "output_path": str(item.output_path),
                "input_root": str(item.input_root),
                "run_status": item.run_status,
                "width": item.width,
                "height": item.height,
                "product_similarity_score": item.product_similarity_score,
                "detected_subject": item.detected_subject,
                "detected_view": item.detected_view,
                "view_confidence": item.view_confidence,
                "subject_confidence": item.subject_confidence,
                "issues": item.issues,
                "review_status": item.review_status,
                "manual_status": item.manual_status,
                "review_note": "",
            }
            for item in report.items
        ]
        payload = {
            "summary": self._review_summary(items),
            "items": items,
        }
        report.manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return report.manifest_path

    def update_review_manifest_status(
        self,
        config: AppConfig,
        job_id: str,
        manual_status: str,
        note: str = "",
    ) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        normalized_status = self._normalize_manual_review_status(manual_status)
        updated = False
        for item in payload.get("items", []):
            if str(item.get("job_id", "")) != job_id:
                continue
            item["manual_status"] = normalized_status
            item["review_note"] = note
            if normalized_status == "approved":
                item["review_status"] = "approved"
            elif normalized_status == "revision":
                item["review_status"] = "revision_requested"
            elif normalized_status == "regenerate":
                item["review_status"] = "needs_regeneration"
                issues = list(item.get("issues", []))
                if "MANUAL_REGENERATE" not in issues:
                    issues.append("MANUAL_REGENERATE")
                item["issues"] = issues
            else:
                item["review_status"] = "pending_review"
            updated = True
            break
        if not updated:
            raise KeyError(f"review item not found: {job_id}")
        payload["summary"] = self._review_summary(payload.get("items", []))
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest_path

    def export_review_manifest_csv(self, config: AppConfig, output_path: Path | None = None) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        output_path = output_path or (config.log_root / "review_manifest.csv")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fields = [
            "job_id",
            "product_name",
            "model_breed",
            "scene_id",
            "view",
            "review_status",
            "manual_status",
            "review_note",
            "run_status",
            "issues",
            "width",
            "height",
            "product_similarity_score",
            "detected_subject",
            "detected_view",
            "view_confidence",
            "subject_confidence",
            "output_path",
            "input_root",
        ]
        with output_path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            for item in payload.get("items", []):
                writer.writerow(
                    {
                        field: ";".join(str(value) for value in item.get(field, []))
                        if field == "issues"
                        else item.get(field, "")
                        for field in fields
                    }
                )
        return output_path

    def regenerate_review_items(
        self,
        config: AppConfig,
        adapter: WorkflowAdapter | None = None,
        min_width: int = 512,
        min_height: int = 512,
        min_product_similarity: float = 0.0,
        include_auto_failed: bool = False,
    ) -> BatchRunSummary:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        requested_items = self._select_review_regeneration_items(payload, include_auto_failed=include_auto_failed)
        jobs = []
        original_ids_by_job_key = {}
        for item in requested_items:
            input_root = Path(str(item.get("input_root", "")))
            if not input_root.exists():
                continue
            selection = RenderSelection(
                model_breed=str(item.get("model_breed", "")),
                scene_names=[str(item.get("scene_id", ""))],
            )
            planned = self.plan_jobs(config, input_root, str(item.get("product_name", "")), selection=selection)
            for job in planned:
                if job.scene_id == item.get("scene_id") and job.view == item.get("view") and job.model_breed == item.get("model_breed"):
                    jobs.append(job)
                    original_ids_by_job_key[(job.product_name, job.model_breed, job.scene_id, job.view)] = str(item.get("job_id", ""))
                    break
        summary = self.run_manager.run_batch(jobs, adapter or WorkflowAdapter(), config.workflow_template_path, config.log_root)
        if jobs:
            refreshed = self.audit_outputs(
                config,
                min_width=min_width,
                min_height=min_height,
                min_product_similarity=min_product_similarity,
            )
            self.write_review_manifest(config, refreshed)
            new_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            for item in new_payload.get("items", []):
                key = (item.get("product_name"), item.get("model_breed"), item.get("scene_id"), item.get("view"))
                original_id = original_ids_by_job_key.get(key)
                if original_id:
                    item["rerun_job_id"] = item.get("job_id", "")
                    item["job_id"] = original_id
                    item["previous_job_id"] = original_id
            new_payload["summary"] = self._review_summary(new_payload.get("items", []))
            manifest_path.write_text(json.dumps(new_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary

    def preview_review_regeneration_plan(self, config: AppConfig, include_auto_failed: bool = False) -> ReviewRegenerationPlan:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        requested_items = self._select_review_regeneration_items(payload, include_auto_failed=include_auto_failed)
        items = [
            ReviewRegenerationPlanItem(
                job_id=str(item.get("job_id", "")),
                product_name=str(item.get("product_name", "")),
                model_breed=str(item.get("model_breed", "")),
                scene_id=str(item.get("scene_id", "")),
                view=str(item.get("view", "")),
                input_root=Path(str(item.get("input_root", ""))),
                output_path=Path(str(item.get("output_path", ""))),
                review_status=str(item.get("review_status", "")),
                issues=[str(issue) for issue in item.get("issues", [])],
            )
            for item in requested_items
        ]
        return ReviewRegenerationPlan(total=len(items), include_auto_failed=include_auto_failed, items=items)

    @staticmethod
    def _select_review_regeneration_items(payload: dict, include_auto_failed: bool) -> list[dict]:
        return [
            item
            for item in payload.get("items", [])
            if item.get("manual_status") == "regenerate"
            or "MANUAL_REGENERATE" in item.get("issues", [])
            or (include_auto_failed and item.get("review_status") == "needs_regeneration")
        ]

    @staticmethod
    def _normalize_manual_review_status(status: str) -> str:
        normalized = status.strip()
        if normalized not in {"", "approved", "revision", "regenerate"}:
            raise ValueError(f"unsupported review status: {status}")
        return normalized

    @staticmethod
    def _review_summary(items: list[dict]) -> dict:
        total = len(items)
        pending_review = sum(1 for item in items if item.get("review_status") == "pending_review")
        approved = sum(1 for item in items if item.get("review_status") == "approved")
        revision_requested = sum(1 for item in items if item.get("review_status") == "revision_requested")
        needs_regeneration = sum(1 for item in items if item.get("review_status") == "needs_regeneration")
        return {
            "total": total,
            "pending_review": pending_review,
            "approved": approved,
            "revision_requested": revision_requested,
            "needs_regeneration": needs_regeneration,
            "passed": total > 0 and pending_review == 0 and revision_requested == 0 and needs_regeneration == 0,
        }

    @staticmethod
    def _read_library_payload(path: Path, top_key: str) -> dict[str, dict]:
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        entries = payload.get(top_key, payload)
        if isinstance(entries, dict):
            return {str(key): dict(value) for key, value in entries.items() if isinstance(value, dict)}
        if isinstance(entries, list):
            result = {}
            for item in entries:
                if not isinstance(item, dict):
                    continue
                key = item.get("model_id") or item.get("scene_id") or item.get("id") or item.get("name")
                if key:
                    result[str(key)] = dict(item)
            return result
        return {}

    @staticmethod
    def _default_model_prompt_entry(asset) -> dict[str, str]:
        species_label = "猫咪" if asset.species == "cat" else "狗狗"
        return {
            "positive_prompt": f"固定{asset.breed}{species_label}模特，{asset.label}，参考图 {asset.reference_image.name}，商业宠物服饰电商摄影质感",
            "style_constraints": f"固定同一只{asset.breed}模特身份，保持五官、体型、毛发颜色、腿长比例和面部特征稳定，不改变品种",
        }

    @staticmethod
    def _default_scene_prompt_entry(asset) -> dict[str, str]:
        return {
            "positive_prompt": f"{asset.label}场景，参考背景 {asset.background_image.name}，商业宠物服饰电商摄影构图",
            "style_constraints": "保持场景光线、色调、布景和构图稳定，不新增无关道具，不遮挡服装细节",
        }

    @staticmethod
    def _load_audit_items(
        db_path: Path,
        min_width: int,
        min_height: int,
        min_product_similarity: float,
        view_classifier=None,
    ) -> list[OutputAuditItem]:
        if not db_path.exists():
            return []
        connection = sqlite3.connect(db_path)
        try:
            rows = connection.execute(
                """
                SELECT job_id, product_name, scene_id, model_breed, view, output_path, input_root, status
                FROM run_logs
                WHERE NOT (product_name = '' AND model_breed = '' AND view = '' AND output_path = '')
                ORDER BY product_name, scene_id, view, job_id
                """
            ).fetchall()
        finally:
            connection.close()
        deduped_rows = {}
        for row in rows:
            product_name, scene_id, model_breed, view = str(row[1]), str(row[2]), str(row[3]), str(row[4])
            dedupe_key = (product_name, model_breed, scene_id, view)
            existing = deduped_rows.get(dedupe_key)
            if existing is None or (not str(existing[6] or "") and str(row[6] or "")):
                deduped_rows[dedupe_key] = row
        return [
            PipelineService._audit_row(
                row,
                min_width=min_width,
                min_height=min_height,
                min_product_similarity=min_product_similarity,
                view_classifier=view_classifier,
            )
            for row in deduped_rows.values()
        ]

    @staticmethod
    def _audit_row(row, min_width: int, min_height: int, min_product_similarity: float, view_classifier=None) -> OutputAuditItem:
        job_id, product_name, scene_id, model_breed, view, output_path_text, input_root_text, run_status = row
        output_path = Path(output_path_text or "")
        input_root = Path(input_root_text or "")
        issues: list[str] = []
        width = 0
        height = 0
        product_similarity_score = 0.0
        detected_subject = ""
        detected_view = ""
        view_confidence = 0.0
        subject_confidence = 0.0
        if run_status != "success":
            issues.append("JOB_NOT_SUCCESS")
        if not output_path_text:
            issues.append("OUTPUT_PATH_MISSING")
        elif not output_path.exists():
            issues.append("OUTPUT_MISSING")
        else:
            try:
                with Image.open(output_path) as image:
                    width, height = image.size
            except Exception:  # noqa: BLE001
                issues.append("OUTPUT_UNREADABLE")
            else:
                if width < min_width or height < min_height:
                    issues.append("OUTPUT_TOO_SMALL")
                reference_path = input_root / f"product_{view}.png"
                if min_product_similarity > 0 and reference_path.exists():
                    product_similarity_score = PipelineService._image_similarity(output_path, reference_path)
                    if product_similarity_score < min_product_similarity:
                        issues.append("PRODUCT_REFERENCE_LOW_SIMILARITY")
                if view_classifier is not None:
                    visual_result = PipelineService._classify_output_anchor(output_path, view_classifier)
                    detected_subject = visual_result.get("subject", "")
                    detected_view = visual_result.get("view", "")
                    view_confidence = float(visual_result.get("score", 0.0) or 0.0)
                    subject_confidence = float(visual_result.get("subject_score", 0.0) or 0.0)
                    if not detected_subject or not detected_view:
                        issues.append("VIEW_CLASSIFIER_FAILED")
                    elif detected_subject != "model":
                        issues.append("OUTPUT_SUBJECT_NOT_MODEL")
                    elif detected_view != str(view):
                        issues.append("VIEW_ANCHOR_MISMATCH")
        review_status = "pending_review" if not issues else "needs_regeneration"
        return OutputAuditItem(
            job_id=str(job_id),
            product_name=str(product_name),
            scene_id=str(scene_id),
            model_breed=str(model_breed),
            view=str(view),
            output_path=output_path,
            input_root=input_root,
            run_status=str(run_status),
            width=width,
            height=height,
            product_similarity_score=product_similarity_score,
            detected_subject=detected_subject,
            detected_view=detected_view,
            view_confidence=view_confidence,
            subject_confidence=subject_confidence,
            issues=issues,
            review_status=review_status,
        )

    @staticmethod
    def _classify_output_anchor(output_path: Path, view_classifier) -> dict:
        try:
            report = view_classifier.classify_bundle([output_path])
            subjects = report.get("subjects", {})
            return dict(subjects.get(str(output_path), {}))
        except Exception:  # noqa: BLE001
            return {}

    @staticmethod
    def _image_similarity(first_path: Path, second_path: Path) -> float:
        with Image.open(first_path) as first, Image.open(second_path) as second:
            first_image = first.convert("RGB").resize((32, 32))
            second_image = second.convert("RGB").resize((32, 32))
            first_bytes = first_image.tobytes()
            second_bytes = second_image.tobytes()
        if not first_bytes or not second_bytes:
            return 0.0
        total = 0.0
        pixel_count = min(len(first_bytes), len(second_bytes)) // 3
        for index in range(pixel_count * 3):
            total += abs(first_bytes[index] - second_bytes[index]) / (255 * 3)
        return max(0.0, 1.0 - (total / pixel_count))

    @classmethod
    def format_preflight_report(cls, report: PreflightReport) -> str:
        status = "通过" if report.passed else "未通过"
        lines = [
            f"预检{status}: {report.product_ref}",
            f"- 输入目录: {report.input_root}",
            f"- 任务: {report.job_count}",
            f"- 视角: {', '.join(report.views) if report.views else '-'}",
            f"- 场景: {', '.join(report.scenes) if report.scenes else '-'}",
            f"- 模特: {', '.join(report.model_breeds) if report.model_breeds else '-'}",
        ]
        if report.issues:
            lines.append("- 问题:")
            lines.extend(f"  [{issue.code}] {issue.message}" for issue in report.issues)
        return "\n".join(lines)

    @classmethod
    def format_batch_preflight_report(cls, report: BatchPreflightReport) -> str:
        lines = [f"批量预检: 产品 {report.passed}/{report.total} 通过, 未通过 {report.failed}"]
        for item in report.reports:
            lines.append(cls.format_preflight_report(item))
        return "\n".join(lines)

    @staticmethod
    def format_readiness_report(report: ReadinessReport) -> str:
        lines = [
            f"生产就绪: {'是' if report.ready else '否'}",
            f"- 产品: {report.product_ref}",
            f"- 输入目录: {report.input_root}",
            f"- 工作流: {report.workflow_template_path}",
            f"- 引擎: {report.engine_mode or '-'}",
            f"- 任务: {report.job_count}",
            f"- 模特资产: {report.model_asset_count}",
            f"- 场景资产: {report.scene_asset_count}",
        ]
        if report.issues:
            lines.append("- 问题:")
            lines.extend(f"  [{issue.code}] {issue.message}" for issue in report.issues)
        return "\n".join(lines)

    @staticmethod
    def format_output_audit_report(report: OutputAuditReport) -> str:
        status = "通过" if report.passed else "需处理"
        lines = [
            f"输出审核{status}: {report.ready_for_review}/{report.total} 待人工审核, 需重出 {report.needs_regeneration}",
            f"- 审核清单: {report.manifest_path}",
        ]
        for item in report.items:
            issue_text = ", ".join(item.issues) if item.issues else "-"
            visual_text = ""
            if item.detected_subject or item.detected_view:
                visual_text = f", 视觉: {item.detected_subject or '-'}/{item.detected_view or '-'} {item.view_confidence:.2f}"
            lines.append(
                f"- {item.product_name} / {item.model_breed} / {item.scene_id} / {item.view}: "
                f"{item.review_status}, {item.width}x{item.height}{visual_text}, 问题: {issue_text}"
            )
        return "\n".join(lines)

    @staticmethod
    def format_review_regeneration_plan(plan: ReviewRegenerationPlan) -> str:
        scope = "人工标记 + 自动失败" if plan.include_auto_failed else "仅人工标记"
        lines = [f"重出预览: {plan.total} 个任务, 范围: {scope}"]
        for item in plan.items:
            issue_text = ", ".join(item.issues) if item.issues else "-"
            lines.append(
                f"- {item.product_name} / {item.model_breed} / {item.scene_id} / {item.view}: "
                f"{item.review_status}, 问题: {issue_text}"
            )
        return "\n".join(lines)

    @staticmethod
    def _preflight_engine_issue(workflow_template_path: Path) -> PreflightIssue | None:
        if not workflow_template_path.exists():
            return PreflightIssue(code="WORKFLOW_MISSING", message=f"工作流模板不存在: {workflow_template_path}")
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        if workflow.get("engine_mode") == "openai_image_edit":
            if workflow.get("api_key") or os.environ.get("OPENAI_API_KEY"):
                return None
            return PreflightIssue(code="OPENAI_API_KEY_MISSING", message="OPENAI_API_KEY 未设置，无法调用 OpenAI Image API")
        if workflow.get("engine_mode") != "comfyui_http":
            return None
        endpoint = str(workflow.get("endpoint", "http://127.0.0.1:8188/prompt"))
        health = check_comfyui_endpoint(endpoint.rsplit("/", 1)[0])
        if health.ok:
            return None
        return PreflightIssue(code="COMFYUI_UNREACHABLE", message=health.message)

    def _attach_prompt_fragments(self, config: AppConfig, jobs) -> None:
        positive, negative = self._read_prompt_template(config.prompt_template_path)
        anchor_text = self._read_optional_text(config.anchor_rules_path)
        for job in jobs:
            job.locked_params["prompt_positive"] = positive
            job.locked_params["prompt_negative"] = negative
            job.locked_params["anchor_rules"] = self._extract_anchor_rules(anchor_text, job.view)

    @classmethod
    def _read_prompt_template(cls, path: Path | None) -> tuple[str, str]:
        text = cls._read_optional_text(path)
        if not text:
            return "", ""
        negative_markers = ["## 6. 全局负面 Prompt", "## 全局负面 Prompt", "## 6. 全局负面"]
        for marker in negative_markers:
            if marker in text:
                positive, negative = text.split(marker, 1)
                return positive.strip(), negative.strip()
        return text.strip(), ""

    @staticmethod
    def _read_optional_text(path: Path | None) -> str:
        if path is None or not path.exists():
            return ""
        return path.read_text(encoding="utf-8").strip()

    @staticmethod
    def _load_workflow_views(workflow_template_path: Path) -> list[str]:
        if not workflow_template_path.exists():
            return ["front"]
        payload = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        views = payload.get("views") or ["front"]
        return [str(view) for view in views if str(view).strip()] or ["front"]

    @classmethod
    def _extract_anchor_rules(cls, text: str, view: str) -> str:
        if not text:
            return ""
        sections = cls._split_markdown_sections(text)
        selected_titles = ["总原则"]
        if view == "back":
            selected_titles.append("背面")
        elif view == "side":
            selected_titles.append("侧面")
        else:
            selected_titles.append("正面")
        selected_titles.extend(["全局负面", "负面约束"])
        selected = []
        for title, body in sections:
            if any(keyword in title for keyword in selected_titles):
                selected.append(f"{title}\n{body}".strip())
        if selected:
            return "\n\n".join(selected)
        return text.strip()

    @staticmethod
    def _split_markdown_sections(text: str) -> list[tuple[str, str]]:
        sections: list[tuple[str, str]] = []
        current_title = ""
        current_lines: list[str] = []
        for line in text.splitlines():
            if line.startswith("## "):
                if current_title or current_lines:
                    sections.append((current_title, "\n".join(current_lines).strip()))
                current_title = line.lstrip("#").strip()
                current_lines = []
            else:
                if current_title:
                    current_lines.append(line)
        if current_title or current_lines:
            sections.append((current_title, "\n".join(current_lines).strip()))
        return sections

    def run_batch(
        self,
        config: AppConfig,
        batch_root: Path,
        adapter: WorkflowAdapter | None = None,
        selection: RenderSelection | None = None,
    ) -> BatchProductRunSummary:
        item_summaries: list[ProductBatchItemSummary] = []
        rules = None
        shared_assets = None
        for bundle in discover_product_inputs(batch_root):
            try:
                if rules is None or shared_assets is None:
                    rules, shared_assets = self.preload(config, bundle.input_root)
                assets = self._with_input_root(shared_assets, bundle.input_root)
                product = self.resolve_product(config, bundle.product_name)
                jobs = self._plan_with_preloaded(config, product, rules, assets, selection=selection)
                self._attach_prompt_fragments(config, jobs)
                summary = self.run_manager.run_batch(
                    jobs,
                    adapter or WorkflowAdapter(),
                    config.workflow_template_path,
                    config.log_root,
                )
                item_summaries.append(
                    ProductBatchItemSummary(
                        product_name=bundle.product_name,
                        input_root=bundle.input_root,
                        job_summary=summary,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                item_summaries.append(
                    ProductBatchItemSummary(
                        product_name=bundle.product_name,
                        input_root=bundle.input_root,
                        error_message=str(exc),
                    )
                )
        products_total = len(item_summaries)
        products_succeeded = sum(
            1
            for item in item_summaries
            if item.job_summary is not None
            and not item.error_message
            and item.job_summary.total > 0
            and item.job_summary.succeeded == item.job_summary.total
            and item.job_summary.failed == 0
        )
        products_failed = products_total - products_succeeded
        return BatchProductRunSummary(
            products_total=products_total,
            products_succeeded=products_succeeded,
            products_failed=products_failed,
            item_summaries=item_summaries,
        )

    @staticmethod
    def format_batch_summary(summary: BatchProductRunSummary) -> str:
        lines = [
            f"批量完成: 产品 {summary.products_succeeded}/{summary.products_total} 成功, 失败 {summary.products_failed}",
        ]
        for item in summary.item_summaries:
            if item.job_summary is not None:
                lines.append(
                    f"- {item.product_name}: 任务 {item.job_summary.succeeded}/{item.job_summary.total} 成功, 失败 {item.job_summary.failed}"
                )
            else:
                lines.append(f"- {item.product_name}: 失败 - {item.error_message}")
        return "\n".join(lines)

    @staticmethod
    def _with_input_root(assets, input_root: Path):
        from .models import AssetIndex

        input_images = {
            "product_front": input_root / "product_front.png",
            "product_back": input_root / "product_back.png",
            "product_side": input_root / "product_side.png",
            "model_front": input_root / "model_front.png",
            "model_back": input_root / "model_back.png",
            "model_side": input_root / "model_side.png",
        }
        missing = [str(path) for path in input_images.values() if not path.exists()]
        if missing:
            raise FileNotFoundError(f"Missing required input images: {missing}")
        return AssetIndex(
            models_by_breed=assets.models_by_breed,
            scenes_by_name=assets.scenes_by_name,
            input_images=input_images,
        )
