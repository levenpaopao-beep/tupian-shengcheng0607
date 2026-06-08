from __future__ import annotations

import csv
import json
import os
import shlex
import shutil
import sqlite3
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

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
    DeliveryPackageValidationReport,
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
from .workflow_requirements import production_requirement_issues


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

    def plan_jobs(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        selection: RenderSelection | None = None,
        output_root: Path | None = None,
    ):
        rules, assets = self.preload(config, input_root)
        product = self.resolve_product(config, product_ref)
        jobs = self._plan_with_preloaded(config, product, rules, assets, selection=selection, output_root=output_root)
        self._attach_prompt_fragments(config, jobs)
        return jobs

    def _plan_with_preloaded(
        self,
        config: AppConfig,
        product,
        rules,
        assets,
        selection: RenderSelection | None = None,
        output_root: Path | None = None,
    ):
        return self.planner.plan(
            product,
            rules,
            assets,
            output_root or config.output_root,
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
        should_stop=None,
    ) -> BatchRunSummary:
        jobs = self.plan_jobs(config, input_root, product_ref, selection=selection)
        if max_jobs is not None:
            jobs = jobs[:max_jobs]
        return self.run_manager.run_batch(
            jobs,
            adapter or WorkflowAdapter(),
            config.workflow_template_path,
            config.log_root,
            should_stop=should_stop,
        )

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

        issues.extend(
            PreflightIssue(code=issue.code, message=issue.message)
            for issue in production_requirement_issues(config.workflow_template_path)
        )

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
        preset = ScenePresetStore().create_from_reference(
            scene_root=config.scene_library_path,
            scene_name=scene_name,
            category=category,
            note=note,
            image_paths=image_paths,
            default_model_breed=default_model_breed,
        )
        self.build_asset_prompt_libraries(config)
        return preset

    def delete_scene_preset(self, config: AppConfig, scene_name: str) -> bool:
        return self.safe_delete_scene_preset(config, scene_name)

    def create_model_preset(
        self,
        config: AppConfig,
        model_name: str,
        species: str,
        breed: str,
        note: str,
        reference_image: Path,
        back_image: Path | None = None,
        side_image: Path | None = None,
    ):
        preset = ModelPresetStore().save(
            model_root=config.model_library_path,
            model_name=model_name,
            species=species,
            breed=breed,
            note=note,
            reference_image=reference_image,
            back_image=back_image,
            side_image=side_image,
        )
        self.build_asset_prompt_libraries(config)
        return preset

    def delete_model_preset(self, config: AppConfig, model_name: str) -> bool:
        deleted = ModelPresetStore().delete(config.model_library_path, model_name)
        if deleted:
            self._remove_asset_prompt(config.model_library_path / "模特风格解析库.json", "models", model_name)
        return deleted

    def update_model_prompt(
        self,
        config: AppConfig,
        model_id: str,
        positive_prompt: str,
        negative_prompt: str,
        note: str = "",
    ) -> Path:
        try:
            manifest_path = self._find_model_manifest(config.model_library_path, model_id)
        except FileNotFoundError:
            self._upsert_asset_prompt(
                config.model_library_path / "模特风格解析库.json",
                "models",
                model_id,
                positive_prompt=positive_prompt.strip(),
                negative_prompt=negative_prompt.strip(),
                style_constraints=note.strip(),
            )
            return config.model_library_path / "模特风格解析库.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["positive_prompt"] = positive_prompt.strip()
        payload["negative_prompt"] = negative_prompt.strip()
        payload["note"] = note.strip()
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self._upsert_asset_prompt(
            config.model_library_path / "模特风格解析库.json",
            "models",
            str(payload.get("model_id", model_id)),
            positive_prompt=payload["positive_prompt"],
            negative_prompt=payload["negative_prompt"],
            style_constraints=payload["note"],
        )
        return manifest_path

    def safe_delete_scene_preset(self, config: AppConfig, scene_name: str) -> bool:
        deleted = ScenePresetStore().delete(config.scene_library_path, scene_name)
        if deleted:
            self._remove_asset_prompt(config.scene_library_path / "场景风格解析库.json", "scenes", scene_name.split("#", 1)[0])
        return deleted

    def update_scene_prompt(
        self,
        config: AppConfig,
        scene_id: str,
        positive_prompt: str,
        negative_prompt: str,
        note: str = "",
    ) -> Path:
        clean_scene_id = scene_id.split("#", 1)[0]
        manifest_path = config.scene_library_path / clean_scene_id / "manifest.json"
        if not manifest_path.exists():
            self._upsert_asset_prompt(
                config.scene_library_path / "场景风格解析库.json",
                "scenes",
                clean_scene_id,
                positive_prompt=positive_prompt.strip(),
                negative_prompt=negative_prompt.strip(),
                style_constraints=note.strip(),
            )
            return config.scene_library_path / "场景风格解析库.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["positive_prompt"] = positive_prompt.strip()
        payload["negative_prompt"] = negative_prompt.strip()
        payload["note"] = note.strip()
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self._upsert_asset_prompt(
            config.scene_library_path / "场景风格解析库.json",
            "scenes",
            str(payload.get("scene_id", clean_scene_id)),
            positive_prompt=payload["positive_prompt"],
            negative_prompt=payload["negative_prompt"],
            style_constraints=payload["note"],
        )
        return manifest_path

    def build_asset_prompt_libraries(self, config: AppConfig) -> AssetPromptLibraryBuildResult:
        model_library_path = config.model_library_path / "模特风格解析库.json"
        scene_library_path = config.scene_library_path / "场景风格解析库.json"
        model_payload = self._read_library_payload(model_library_path, "models")
        scene_payload = self._read_library_payload(scene_library_path, "scenes")

        models_added = 0
        for asset in self.registry.scan_models(config.model_library_path):
            if asset.model_id in model_payload:
                self._backfill_prompt_entry(model_payload[asset.model_id], self._default_model_prompt_entry(asset))
                continue
            model_payload[asset.model_id] = self._default_model_prompt_entry(asset)
            models_added += 1

        scenes_added = 0
        for asset in self.registry.scan_scenes(config.scene_library_path):
            if asset.scene_id in scene_payload:
                self._backfill_prompt_entry(scene_payload[asset.scene_id], self._default_scene_prompt_entry(asset))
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

    @staticmethod
    def _remove_asset_prompt(library_path: Path, top_key: str, key: str) -> None:
        if not library_path.exists():
            return
        payload = json.loads(library_path.read_text(encoding="utf-8"))
        entries = payload.get(top_key, payload)
        if isinstance(entries, dict):
            entries.pop(key, None)
        library_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _upsert_asset_prompt(
        library_path: Path,
        top_key: str,
        key: str,
        positive_prompt: str,
        negative_prompt: str,
        style_constraints: str,
    ) -> None:
        payload = {"models" if top_key == "models" else "scenes": {}} if not library_path.exists() else json.loads(library_path.read_text(encoding="utf-8"))
        entries = payload.setdefault(top_key, {})
        entries[key] = {
            "positive_prompt": positive_prompt,
            "negative_prompt": negative_prompt,
            "style_constraints": style_constraints,
        }
        library_path.parent.mkdir(parents=True, exist_ok=True)
        library_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _find_model_manifest(model_root: Path, model_id: str) -> Path:
        for manifest in model_root.glob("*/*/*/manifest.json"):
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            if payload.get("model_id") == model_id or manifest.parent.name == model_id:
                return manifest
        raise FileNotFoundError(f"Model preset not found: {model_id}")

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
                "generation_engine": "pipeline",
                "issues": item.issues,
                "quality_issues": [],
                "product_semantic_checks": self._default_product_semantic_checks(),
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

    def update_review_manifest_quality_issues(
        self,
        config: AppConfig,
        job_id: str,
        quality_issues: list[str],
        note: str = "",
    ) -> Path:
        allowed = {"product_detail", "garment_fit", "view_anchor", "model_identity", "scene_match"}
        normalized_issues = []
        for issue in quality_issues:
            value = str(issue).strip()
            if value not in allowed:
                raise ValueError(f"unsupported quality issue: {value}")
            if value not in normalized_issues:
                normalized_issues.append(value)

        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        updated = False
        for item in payload.get("items", []):
            if str(item.get("job_id", "")) != job_id:
                continue
            item["quality_issues"] = normalized_issues
            item["review_note"] = note
            if normalized_issues and item.get("review_status") != "needs_regeneration":
                item["review_status"] = "revision_requested"
                item["manual_status"] = "revision"
            elif not normalized_issues and item.get("review_status") == "revision_requested":
                item["review_status"] = "pending_review"
                item["manual_status"] = ""
            updated = True
            break
        if not updated:
            raise KeyError(f"review item not found: {job_id}")
        payload["summary"] = self._review_summary(payload.get("items", []))
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest_path

    def delete_review_manifest_item(self, config: AppConfig, job_id: str) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        original_items = payload.get("items", [])
        items = [item for item in original_items if str(item.get("job_id", "")) != job_id]
        if len(items) == len(original_items):
            raise KeyError(f"review item not found: {job_id}")
        payload["items"] = items
        payload["summary"] = self._review_summary(items)
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest_path

    def delete_all_review_manifest_items(self, config: AppConfig) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["items"] = []
        payload["summary"] = self._review_summary([])
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest_path

    def export_review_manifest_csv(self, config: AppConfig, output_path: Path | None = None) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        changed = self._backfill_review_manifest_payload(payload)
        if changed:
            payload["summary"] = self._review_summary(payload.get("items", []))
            manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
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
            "generation_engine",
            "prompt_summary",
            "reference_images",
            "issues",
            "quality_issues",
            "product_semantic_checks",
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
                        field: self._csv_value(field, item.get(field, ""))
                        for field in fields
                    }
                )
        return output_path

    def import_imagegen_output_to_review(
        self,
        config: AppConfig,
        product_name: str,
        model_breed: str,
        scene_id: str,
        view: str,
        output_path: Path,
        input_root: Path,
        prompt_summary: str = "",
        reference_images: list[Path] | None = None,
    ) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        output_path = output_path.expanduser()
        if not output_path.exists():
            raise FileNotFoundError(output_path)
        with Image.open(output_path) as image:
            width, height = image.size

        if manifest_path.exists():
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        else:
            payload = {"summary": self._review_summary([]), "items": []}

        item = {
            "job_id": f"imagegen-{uuid.uuid4()}",
            "product_name": product_name,
            "scene_id": scene_id,
            "model_breed": model_breed,
            "view": view,
            "output_path": str(output_path),
            "input_root": str(input_root),
            "run_status": "imagegen_success",
            "generation_engine": "imagegen",
            "prompt_summary": prompt_summary,
            "reference_images": [str(path) for path in reference_images or []],
            "width": width,
            "height": height,
            "product_similarity_score": 0.0,
            "detected_subject": "",
            "detected_view": "",
            "view_confidence": 0.0,
            "subject_confidence": 0.0,
            "issues": [],
            "quality_issues": [],
            "product_semantic_checks": self._default_product_semantic_checks(),
            "review_status": "pending_review",
            "manual_status": "",
            "review_note": "",
        }
        items = [existing for existing in payload.get("items", []) if str(existing.get("output_path", "")) != str(output_path)]
        items.append(item)
        payload["items"] = items
        payload["summary"] = self._review_summary(items)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest_path

    def imagegen_batch_status(self, config: AppConfig, package_path: Path) -> dict:
        rows = self._read_imagegen_package(package_path)
        imported_paths = self._imported_imagegen_output_paths(config)
        output_exists = 0
        imported = 0
        products: set[str] = set()
        views: set[str] = set()
        scenes: set[str] = set()
        missing_items: list[dict[str, str]] = []
        for row in rows:
            output_path = Path(str(row.get("output_path", ""))).expanduser()
            if output_path.exists():
                output_exists += 1
            else:
                missing_items.append(
                    {
                        "product_name": str(row.get("product_name", "")),
                        "model_breed": str(row.get("model_breed", "")),
                        "scene_id": str(row.get("scene_id", "")),
                        "view": str(row.get("view", "")),
                        "output_path": str(output_path),
                    }
                )
            if str(output_path) in imported_paths:
                imported += 1
            if row.get("product_name"):
                products.add(str(row["product_name"]))
            if row.get("view"):
                views.add(str(row["view"]))
            if row.get("scene_id"):
                scenes.add(str(row["scene_id"]))
        missing_outputs = len(rows) - output_exists
        diagnostic_type = "complete"
        diagnostic_message = "全部任务已生成并可导入审核。"
        if not rows:
            diagnostic_type = "package_empty"
            diagnostic_message = "任务包为空，请先导出 $imagegen 任务包。"
        elif output_exists == 0:
            diagnostic_type = "model_generation_not_started"
            diagnostic_message = "任务包已导出，但还没有任何图片落盘。请按任务包调用 $imagegen 生成。"
        elif missing_outputs > 0:
            diagnostic_type = "imagegen_pressure_or_partial_generation"
            diagnostic_message = (
                f"已有 {output_exists}/{len(rows)} 张落盘，剩余 {missing_outputs} 张未生成。"
                "如果连续调用 $imagegen 出现服务端错误，通常是模型服务压力、额度或冷却限制；请降低批量节奏，等待冷却后只重试缺失项。"
            )
        elif imported < output_exists:
            diagnostic_type = "pending_import"
            diagnostic_message = f"图片已全部落盘，还有 {output_exists - imported} 张待导入审核。"
        return {
            "package_path": str(package_path),
            "total": len(rows),
            "output_exists": output_exists,
            "missing_outputs": missing_outputs,
            "imported": imported,
            "pending_import": max(0, output_exists - imported),
            "products": sorted(products),
            "views": sorted(views),
            "scenes": sorted(scenes),
            "diagnostic_type": diagnostic_type,
            "diagnostic_message": diagnostic_message,
            "missing_items": missing_items[:30],
        }

    def import_imagegen_batch_outputs(self, config: AppConfig, package_path: Path) -> dict:
        rows = self._read_imagegen_package(package_path)
        imported_paths = self._imported_imagegen_output_paths(config)
        imported = 0
        skipped_missing = 0
        skipped_existing = 0
        manifest_path = config.log_root / "review_manifest.json"
        for row in rows:
            output_path = Path(str(row.get("output_path", ""))).expanduser()
            if not output_path.exists():
                skipped_missing += 1
                continue
            if str(output_path) in imported_paths:
                skipped_existing += 1
                continue
            references = [Path(str(item.get("path", ""))) for item in row.get("reference_images", []) if str(item.get("path", "")).strip()]
            manifest_path = self.import_imagegen_output_to_review(
                config,
                product_name=str(row.get("product_name", "")),
                model_breed=str(row.get("model_breed", "")),
                scene_id=str(row.get("scene_id", "")),
                view=str(row.get("view", "")),
                output_path=output_path,
                input_root=Path(str(row.get("input_root", ""))).expanduser(),
                prompt_summary=str(row.get("prompt_summary", "")),
                reference_images=references,
            )
            imported_paths.add(str(output_path))
            imported += 1
        return {
            "package_path": str(package_path),
            "manifest_path": str(manifest_path),
            "total": len(rows),
            "imported": imported,
            "skipped_missing": skipped_missing,
            "skipped_existing": skipped_existing,
        }

    def export_imagegen_job_package(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        output_path: Path | None = None,
        selection: RenderSelection | None = None,
        max_jobs: int | None = None,
        output_root: Path | None = None,
    ) -> Path:
        jobs = self.plan_jobs(config, input_root, product_ref, selection=selection, output_root=output_root)
        if max_jobs is not None:
            jobs = jobs[:max_jobs]
        output_path = output_path or (config.log_root / "imagegen_jobs.jsonl")
        return self._write_imagegen_job_package(jobs, input_root, output_path)

    def export_imagegen_batch_job_package(
        self,
        config: AppConfig,
        batch_root: Path,
        output_path: Path | None = None,
        selection: RenderSelection | None = None,
        max_jobs: int | None = None,
        output_root: Path | None = None,
    ) -> Path:
        package_items: list[tuple[object, Path]] = []
        for bundle in discover_product_inputs(batch_root):
            jobs = self.plan_jobs(config, bundle.input_root, bundle.product_name, selection=selection, output_root=output_root)
            for job in jobs:
                package_items.append((job, bundle.input_root))
                if max_jobs is not None and len(package_items) >= max_jobs:
                    break
            if max_jobs is not None and len(package_items) >= max_jobs:
                break
        output_path = output_path or (config.log_root / "imagegen_batch_jobs.jsonl")
        return self._write_imagegen_job_package_items(package_items, output_path)

    def export_delivery_package(
        self,
        config: AppConfig,
        product_name: str,
        model_breed: str,
        output_root: Path,
    ) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        output_root.mkdir(parents=True, exist_ok=True)
        for stale_path in [*output_root.glob("*.png"), output_root / "manifest.json", output_root / "交付清单.md"]:
            if stale_path.is_file():
                stale_path.unlink()
        items = [
            item
            for item in payload.get("items", [])
            if item.get("generation_engine") == "imagegen"
            and item.get("review_status") == "pending_review"
            and item.get("product_name") == product_name
            and item.get("model_breed") == model_breed
        ]
        items.sort(key=lambda item: (str(item.get("scene_id", "")), self._view_sort_key(str(item.get("view", ""))), str(item.get("output_path", ""))))
        delivery_items = []
        for index, item in enumerate(items, start=1):
            source_path = Path(str(item.get("output_path", "")))
            if not source_path.exists():
                continue
            scene_id = str(item.get("scene_id", "scene"))
            view = str(item.get("view", "view"))
            delivery_name = f"{index:02d}-{scene_id}-{view}.png"
            delivery_path = output_root / delivery_name
            shutil.copy2(source_path, delivery_path)
            with Image.open(delivery_path) as image:
                width, height = image.size
            delivery_items.append(
                {
                    "product_name": product_name,
                    "model_breed": model_breed,
                    "scene_id": scene_id,
                    "model_view": view,
                    "product_anchor_view": self._product_anchor_view_for_model_view(view),
                    "reference_images": self._delivery_reference_images(item, view),
                    "qa_expectations": self._delivery_qa_expectations(view),
                    "review_status": str(item.get("review_status", "")),
                    "review_output_path": str(source_path),
                    "delivery_path": str(delivery_path),
                    "width": width,
                    "height": height,
                }
            )
        contact_sheet = self._write_delivery_contact_sheet(output_root, delivery_items)
        qa_sheet = self._write_delivery_qa_sheet(output_root, delivery_items)
        (output_root / "manifest.json").write_text(
            json.dumps({"items": delivery_items, "contact_sheet": str(contact_sheet), "qa_sheet": str(qa_sheet)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._write_delivery_readme(output_root, delivery_items, contact_sheet, qa_sheet)
        return output_root

    def validate_delivery_package(self, package_root: Path) -> DeliveryPackageValidationReport:
        package_root = package_root.expanduser()
        issues: list[str] = []
        warnings: list[str] = []
        if not package_root.exists():
            return DeliveryPackageValidationReport(
                package_root=package_root,
                passed=False,
                item_count=0,
                file_count=0,
                issues=["PACKAGE_ROOT_MISSING"],
            )
        file_count = len([path for path in package_root.iterdir() if path.is_file()])
        manifest_path = package_root / "manifest.json"
        if not manifest_path.exists():
            return DeliveryPackageValidationReport(
                package_root=package_root,
                passed=False,
                item_count=0,
                file_count=file_count,
                issues=["MANIFEST_MISSING"],
            )
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return DeliveryPackageValidationReport(
                package_root=package_root,
                passed=False,
                item_count=0,
                file_count=file_count,
                issues=["MANIFEST_INVALID"],
            )
        items = payload.get("items", [])
        if not isinstance(items, list) or not items:
            issues.append("DELIVERY_ITEMS_EMPTY")
            items = []
        contact_sheet = Path(str(payload.get("contact_sheet", "")))
        if not contact_sheet.exists():
            issues.append("CONTACT_SHEET_MISSING")
        qa_sheet = Path(str(payload.get("qa_sheet", "")))
        if not qa_sheet.exists():
            issues.append("QA_SHEET_MISSING")
        readme_path = package_root / "交付清单.md"
        if not readme_path.exists():
            issues.append("DELIVERY_CHECKLIST_MISSING")
        for index, item in enumerate(items, start=1):
            delivery_path = Path(str(item.get("delivery_path", "")))
            if not delivery_path.exists():
                issues.append(f"DELIVERY_IMAGE_MISSING:{index}")
            review_path = Path(str(item.get("review_output_path", "")))
            if not review_path.exists():
                issues.append(f"REVIEW_SOURCE_MISSING:{index}")
            references = [Path(str(path)) for path in item.get("reference_images", [])]
            if not references:
                issues.append(f"REFERENCE_IMAGES_MISSING:{index}")
            elif any(not path.exists() for path in references):
                issues.append(f"REFERENCE_IMAGE_PATH_MISSING:{index}")
            expectations = item.get("qa_expectations", {})
            if not expectations.get("required") or not expectations.get("forbidden"):
                issues.append(f"QA_EXPECTATIONS_MISSING:{index}")
            if item.get("review_status") != "pending_review":
                warnings.append(f"REVIEW_STATUS_NOT_PENDING:{index}:{item.get('review_status', '')}")
        return DeliveryPackageValidationReport(
            package_root=package_root,
            passed=not issues,
            item_count=len(items),
            file_count=file_count,
            issues=issues,
            warnings=warnings,
        )

    @staticmethod
    def format_delivery_validation_report(report: DeliveryPackageValidationReport) -> str:
        lines = [
            f"delivery-validation passed={'yes' if report.passed else 'no'}",
            f"package_root={report.package_root}",
            f"items={report.item_count}",
            f"files={report.file_count}",
        ]
        if report.issues:
            lines.append("issues:")
            lines.extend(f"- {issue}" for issue in report.issues)
        if report.warnings:
            lines.append("warnings:")
            lines.extend(f"- {warning}" for warning in report.warnings)
        return "\n".join(lines)

    def _write_imagegen_job_package(self, jobs, input_root: Path, output_path: Path) -> Path:
        return self._write_imagegen_job_package_items([(job, input_root) for job in jobs], output_path)

    def _write_imagegen_job_package_items(self, package_items: list[tuple[object, Path]], output_path: Path) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(self._imagegen_job_package_item(job, input_root), ensure_ascii=False) for job, input_root in package_items]
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return output_path

    def regenerate_review_items(
        self,
        config: AppConfig,
        adapter: WorkflowAdapter | None = None,
        min_width: int = 512,
        min_height: int = 512,
        min_product_similarity: float = 0.0,
        include_auto_failed: bool = False,
        max_items: int | None = None,
        view_classifier=None,
    ) -> BatchRunSummary:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        requested_items = self._select_review_regeneration_items(
            payload,
            include_auto_failed=include_auto_failed,
            max_items=max_items,
        )
        jobs = []
        original_ids_by_job_key = {}
        for item in requested_items:
            input_root = Path(str(item.get("input_root", "")))
            if not input_root.exists():
                continue
            selection = RenderSelection(
                model_breed=str(item.get("model_breed", "")),
                scene_names=[str(item.get("scene_id", ""))],
                allow_scene_aliases=True,
            )
            planned = self.plan_jobs(config, input_root, str(item.get("product_name", "")), selection=selection)
            for job in planned:
                if job.view == item.get("view") and job.model_breed == item.get("model_breed"):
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
                view_classifier=view_classifier,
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

    def preview_review_regeneration_plan(
        self,
        config: AppConfig,
        include_auto_failed: bool = False,
        max_items: int | None = None,
    ) -> ReviewRegenerationPlan:
        manifest_path = config.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        requested_items = self._select_review_regeneration_items(
            payload,
            include_auto_failed=include_auto_failed,
            max_items=max_items,
        )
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
    def _select_review_regeneration_items(payload: dict, include_auto_failed: bool, max_items: int | None = None) -> list[dict]:
        items = [
            item
            for item in payload.get("items", [])
            if item.get("manual_status") == "regenerate"
            or "MANUAL_REGENERATE" in item.get("issues", [])
            or (include_auto_failed and item.get("review_status") == "needs_regeneration")
        ]
        if max_items is not None and max_items >= 0:
            return items[:max_items]
        return items

    @staticmethod
    def _default_product_semantic_checks() -> dict[str, str]:
        return {
            "color": "manual_review_required",
            "print_pattern": "manual_review_required",
            "silhouette": "manual_review_required",
            "material_texture": "manual_review_required",
            "structural_details": "manual_review_required",
        }

    @staticmethod
    def _read_imagegen_package(package_path: Path) -> list[dict]:
        package_path = package_path.expanduser()
        if not package_path.exists():
            raise FileNotFoundError(package_path)
        rows = []
        for line in package_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
        return rows

    @staticmethod
    def _imported_imagegen_output_paths(config: AppConfig) -> set[str]:
        manifest_path = config.log_root / "review_manifest.json"
        if not manifest_path.exists():
            return set()
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return set()
        return {
            str(item.get("output_path", ""))
            for item in payload.get("items", [])
            if item.get("generation_engine") == "imagegen" and str(item.get("output_path", "")).strip()
        }

    @classmethod
    def _backfill_review_manifest_payload(cls, payload: dict) -> bool:
        changed = False
        for item in payload.get("items", []):
            if "product_semantic_checks" not in item or not isinstance(item.get("product_semantic_checks"), dict):
                item["product_semantic_checks"] = cls._default_product_semantic_checks()
                changed = True
            if not item.get("generation_engine"):
                item["generation_engine"] = "imagegen" if item.get("run_status") == "imagegen_success" else "pipeline"
                changed = True
            if "prompt_summary" not in item:
                item["prompt_summary"] = ""
                changed = True
            if "reference_images" not in item or not isinstance(item.get("reference_images"), list):
                item["reference_images"] = []
                changed = True
            if "quality_issues" not in item:
                item["quality_issues"] = []
                changed = True
        return changed

    @staticmethod
    def _csv_value(field: str, value) -> str:
        if field in {"issues", "quality_issues", "reference_images"}:
            return ";".join(str(item) for item in value)
        if field == "product_semantic_checks" and isinstance(value, dict):
            return ";".join(f"{key}:{value[key]}" for key in value)
        return value

    @classmethod
    def _imagegen_job_package_item(cls, job, input_root: Path) -> dict:
        product_anchor_view = cls._product_anchor_view_for_model_view(job.view)
        prompt_summary = (
            f"$imagegen product-mockup, {job.product_name}, {job.scene_id}, "
            f"{job.model_breed}, model {job.view}, product anchor {product_anchor_view}, "
            "preserve product color, pattern, silhouette, material and structural details."
        )
        reference_images = [
            {
                "role": "product_anchor_view",
                "path": str(job.input_images.get(f"product_{product_anchor_view}", job.input_images["product_front"])),
            },
            {"role": "fixed_model_view", "path": str(job.locked_params.get("model_view_reference") or job.locked_params.get("model_reference", ""))},
            {"role": "garment_fit_reference", "path": str(job.input_images.get(f"model_{job.view}", job.input_images["model_front"]))},
            {"role": "scene_background", "path": str(job.locked_params.get("scene_background", ""))},
        ]
        return {
            "job_id": job.job_id,
            "generation_engine": "imagegen",
            "product_id": job.product_id,
            "product_name": job.product_name,
            "category": job.category,
            "subcategory": job.subcategory,
            "model_id": job.model_id,
            "model_breed": job.model_breed,
            "scene_id": job.scene_id,
            "view": job.view,
            "model_view": job.view,
            "product_anchor_view": product_anchor_view,
            "input_root": str(input_root),
            "output_path": str(job.output_path),
            "prompt_summary": prompt_summary,
            "prompt": cls._imagegen_prompt(job, reference_images),
            "negative_prompt": str(job.locked_params.get("prompt_negative", "")),
            "reference_images": reference_images,
            "import_command": cls._imagegen_import_command(job, input_root, prompt_summary, reference_images),
        }

    @staticmethod
    def _imagegen_prompt(job, reference_images: list[dict]) -> str:
        reference_text = "; ".join(f"{item['role']}: {item['path']}" for item in reference_images if item.get("path"))
        product_anchor_view = PipelineService._product_anchor_view_for_model_view(job.view)
        parts = [
            "Use case: product-mockup",
            "Asset type: ecommerce pet apparel product image",
            f"Primary request: Generate a polished commercial pet apparel image for {job.product_name}.",
            f"Input images: {reference_text}",
            f"Model view: {job.view}",
            f"Product anchor view: {product_anchor_view}",
            "Fixed model identity reference: use fixed_model_view for pet breed, face, body shape, fur color and identity consistency.",
            "Garment fit reference: use garment_fit_reference only for how this exact garment sits on a pet body; do not copy that reference dog's identity, breed, face or fur.",
            "Important view mapping: model front/back/side describes the pet camera pose. Product front/back/side describes garment product panels, not the pet pose. In this system, product_front is the garment outer display panel normally visible on the dog's back, and product_back is the inner or chest/belly-facing panel. Therefore dog front view uses product_back as the visible chest/belly anchor, dog back view uses product_front as the outer display anchor, and dog side view uses product_side.",
            f"Scene/backdrop: {job.scene_id}; {job.locked_params.get('scene_positive_prompt', job.locked_params.get('scene_prompt', ''))}",
            f"Subject: {job.model_breed} pet model wearing the exact product, {job.view} view.",
            f"Product constraints: {job.locked_params.get('rule_focus', '')} {job.locked_params.get('rule_constraints', '')}",
            f"View anchors: {job.locked_params.get('anchor_rules', '')}",
            f"Lighting and composition: {job.locked_params.get('rule_light', '')}; {job.locked_params.get('rule_elements', '')}; {job.locked_params.get('rule_visual_style', '')}",
            f"Model constraints: {job.locked_params.get('model_positive_prompt', job.locked_params.get('model_prompt', ''))}",
            f"Global positive prompt: {job.locked_params.get('prompt_positive', '')}",
            f"Avoid: {job.locked_params.get('prompt_negative', '')} {job.locked_params.get('model_negative_prompt', '')} {job.locked_params.get('scene_negative_prompt', '')}",
        ]
        return "\n".join(part.strip() for part in parts if part.strip())

    @staticmethod
    def _product_anchor_view_for_model_view(model_view: str) -> str:
        return {
            "front": "back",
            "back": "front",
            "side": "side",
        }.get(model_view, model_view)

    @staticmethod
    def _view_sort_key(view: str) -> int:
        return {"front": 0, "back": 1, "side": 2}.get(view, 99)

    @classmethod
    def _delivery_reference_images(cls, review_item: dict, view: str) -> list[str]:
        references = [str(path) for path in review_item.get("reference_images", []) if str(path).strip()]
        if references:
            return references
        input_root = Path(str(review_item.get("input_root", "")))
        product_anchor_view = cls._product_anchor_view_for_model_view(view)
        fallback_paths = [
            input_root / f"product_{product_anchor_view}.png",
            input_root / f"model_{view}.png",
        ]
        return [str(path) for path in fallback_paths if path.exists()]

    @staticmethod
    def _delivery_qa_expectations(model_view: str) -> dict[str, list[str]]:
        expectations = {
            "front": {
                "required": [
                    "狗狗正面对镜头，胸腹或前襟贴身侧自然可见",
                    "领口、袖口、条纹颜色和下摆流苏保持产品参考关系",
                    "服装贴合狗狗身体，不遮挡面部和前腿结构",
                ],
                "forbidden": [
                    "D 环、牵引孔、背部贴布或背部大图案出现在胸前",
                    "衣服正反面翻转、条纹明显错位或颜色漂移",
                ],
            },
            "back": {
                "required": [
                    "狗狗背面对镜头，服装外侧主展示面清晰可见",
                    "D 环、牵引孔、心形贴或背部装饰位于背部正确区域",
                    "背线中轴、下摆流苏、衣长和尾部避让关系自然",
                ],
                "forbidden": [
                    "胸前扣位、腹部贴身结构被错误放到背部",
                    "背部装饰缺失、倒置、镜像或被随机替换",
                ],
            },
            "side": {
                "required": [
                    "狗狗侧面对镜头，侧身轮廓、衣长和下摆高度清晰",
                    "前后片连接、袖口侧面、背部与胸腹过渡自然",
                    "侧面可见图案边缘、心形贴或流苏位置与产品参考一致",
                ],
                "forbidden": [
                    "侧面误生成纯正面或纯背面",
                    "衣长、袖口、下摆或背线比例明显偏离参考图",
                ],
            },
        }
        return expectations.get(model_view, {"required": ["按当前任务视角核对产品结构和模特姿态"], "forbidden": ["正反面颠倒、结构缺失或产品细节被遮挡"]})

    @classmethod
    def _write_delivery_contact_sheet(cls, output_root: Path, items: list[dict]) -> Path:
        if not items:
            sheet_path = output_root / "00-delivery-contact-sheet.png"
            Image.new("RGB", (640, 360), "white").save(sheet_path)
            return sheet_path
        thumb_w, thumb_h = 360, 480
        label_h = 54
        pad = 24
        cols = min(3, max(1, len(items)))
        rows = (len(items) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * thumb_w + (cols + 1) * pad, rows * (thumb_h + label_h) + (rows + 1) * pad), "white")
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
        except Exception:  # noqa: BLE001
            font = ImageFont.load_default()
        for index, item in enumerate(items):
            col = index % cols
            row = index // cols
            x = pad + col * (thumb_w + pad)
            y = pad + row * (thumb_h + label_h + pad)
            with Image.open(item["delivery_path"]) as image:
                thumb = image.convert("RGB")
                thumb.thumbnail((thumb_w, thumb_h))
                sheet.paste(thumb, (x + (thumb_w - thumb.width) // 2, y + (thumb_h - thumb.height) // 2))
            label = (
                f"{cls._scene_label(str(item['scene_id']))} / "
                f"dog {item['model_view']} / product {item['product_anchor_view']}"
            )
            draw.text((x, y + thumb_h + 8), label, fill=(20, 20, 20), font=font)
        sheet_path = output_root / "00-delivery-contact-sheet.png"
        sheet.save(sheet_path)
        return sheet_path

    @classmethod
    def _write_delivery_qa_sheet(cls, output_root: Path, items: list[dict]) -> Path:
        sheet_path = output_root / "00-reference-qa-sheet.png"
        if not items:
            Image.new("RGB", (640, 360), "white").save(sheet_path)
            return sheet_path
        thumb_w, thumb_h = 280, 280
        label_h = 36
        row_label_w = 190
        pad = 20
        rows = len(items)
        cols = 3
        sheet = Image.new(
            "RGB",
            (row_label_w + cols * thumb_w + (cols + 2) * pad, rows * (thumb_h + label_h) + (rows + 1) * pad),
            "white",
        )
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
            small_font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 15)
        except Exception:  # noqa: BLE001
            font = ImageFont.load_default()
            small_font = ImageFont.load_default()
        for row, item in enumerate(items):
            row_y = pad + row * (thumb_h + label_h + pad)
            row_label = (
                f"{cls._scene_label(str(item['scene_id']))}\n"
                f"dog {item['model_view']}\n"
                f"product {item['product_anchor_view']}"
            )
            draw.multiline_text((pad, row_y + 8), row_label, fill=(20, 20, 20), font=font, spacing=6)
            references = [Path(path) for path in item.get("reference_images", []) if Path(str(path)).exists()]
            cells = [
                ("Product anchor", references[0] if references else None),
                ("Model pose", references[1] if len(references) > 1 else None),
                ("Output", Path(item["delivery_path"])),
            ]
            for col, (label, path) in enumerate(cells):
                x = pad + row_label_w + pad + col * (thumb_w + pad)
                y = row_y
                if path and path.exists():
                    with Image.open(path) as image:
                        thumb = image.convert("RGB")
                        thumb.thumbnail((thumb_w, thumb_h))
                        sheet.paste(thumb, (x + (thumb_w - thumb.width) // 2, y + (thumb_h - thumb.height) // 2))
                draw.text((x, y + thumb_h + 8), label, fill=(20, 20, 20), font=small_font)
        sheet.save(sheet_path)
        return sheet_path

    @classmethod
    def _write_delivery_readme(cls, output_root: Path, items: list[dict], contact_sheet: Path, qa_sheet: Path) -> None:
        lines = [
            "# 正式交付清单",
            "",
            "## 交付范围",
            "",
        ]
        if items:
            first = items[0]
            lines.extend(
                [
                    f"- 产品：{first['product_name']}",
                    f"- 模特：{first['model_breed']}",
                    "- 正反面映射：dog front -> product back；dog back -> product front；dog side -> product side",
                    "- 审核状态：交付源图均来自 pending_review 的 $imagegen 审核记录",
                ]
            )
        else:
            lines.append("- 无可交付图片。")
        lines.extend(["", "## 总览图", "", str(contact_sheet), "", "## QA 对照图", "", str(qa_sheet), "", "## 文件列表", "", "| 场景 | dog view | product anchor | 审核状态 | 尺寸 | 交付文件 | 审核源文件 |", "| --- | --- | --- | --- | --- | --- | --- |"])
        for item in items:
            lines.append(
                f"| {item['scene_id']} | {item['model_view']} | {item['product_anchor_view']} | "
                f"{item['review_status']} | {item['width']}x{item['height']} | {item['delivery_path']} | {item['review_output_path']} |"
            )
        lines.extend(["", "## 视角质检标准", ""])
        for item in items:
            expectations = item.get("qa_expectations", {})
            required = "；".join(expectations.get("required", []))
            forbidden = "；".join(expectations.get("forbidden", []))
            lines.extend(
                [
                    f"### {item['scene_id']} / dog {item['model_view']} / product {item['product_anchor_view']}",
                    "",
                    f"- 应检查：{required}",
                    f"- 禁止：{forbidden}",
                    "",
                ]
            )
        lines.extend(
            [
                "",
                "## 待人工确认项",
                "",
                "- 产品颜色、图案、版型、材质和结构细节是否满足上架标准。",
                "- 模特体型、毛色和场景是否符合品牌审美。",
                "- 如人工确认通过，可在网页审核队列中将对应源输出标记为 approved。",
            ]
        )
        (output_root / "交付清单.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    @staticmethod
    def _scene_label(scene_id: str) -> str:
        labels = {
            "秋日街头": "Autumn street",
            "室内衣帽间": "Indoor wardrobe",
        }
        return labels.get(scene_id, scene_id)

    @staticmethod
    def _imagegen_import_command(job, input_root: Path, prompt_summary: str, reference_images: list[dict]) -> str:
        command = [
            "PYTHONPATH=.",
            "./.venv/bin/python",
            "-m",
            "pet_image_tool",
            "--config",
            "config/app.yaml",
            "--import-imagegen-output",
            str(job.output_path),
            "--product",
            job.product_name,
            "--model-breed",
            job.model_breed,
            "--scene-id",
            job.scene_id,
            "--view",
            job.view,
            "--input-root",
            str(input_root),
            "--imagegen-prompt-summary",
            prompt_summary,
        ]
        for reference in reference_images:
            path = str(reference.get("path", "")).strip()
            if path:
                command.extend(["--imagegen-reference-image", path])
        return " ".join(shlex.quote(part) for part in command)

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
            "negative_prompt": "禁止换脸、改变品种、改变毛色、改变体型、身份漂移、五官变形、wrong breed, inconsistent identity",
            "style_constraints": f"固定同一只{asset.breed}模特身份，保持五官、体型、毛发颜色、腿长比例和面部特征稳定，不改变品种",
        }

    @staticmethod
    def _default_scene_prompt_entry(asset) -> dict[str, str]:
        return {
            "positive_prompt": f"{asset.label}场景，参考背景 {asset.background_image.name}，商业宠物服饰电商摄影构图",
            "negative_prompt": "禁止背景漂移、杂乱道具、光线突变、遮挡服装、主体喧宾夺主、inconsistent background",
            "style_constraints": "保持场景光线、色调、布景和构图稳定，不新增无关道具，不遮挡服装细节",
        }

    @staticmethod
    def _backfill_prompt_entry(entry: dict, defaults: dict[str, str]) -> None:
        for key, value in defaults.items():
            if not str(entry.get(key, "")).strip():
                entry[key] = value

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
                return cls._extract_prompt_text(positive), cls._extract_prompt_text(negative)
        return cls._extract_prompt_text(text), ""

    @staticmethod
    def _extract_prompt_text(text: str) -> str:
        if "```" not in text:
            return text.strip()
        parts = text.split("```")
        blocks: list[str] = []
        for index in range(1, len(parts), 2):
            block = parts[index].strip()
            if block.lower().startswith("text\n"):
                block = block[5:].strip()
            if block:
                blocks.append(block)
        return "\n".join(blocks).strip() or text.strip()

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
        selected_titles = ["总原则", "映射", "产品服装面"]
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
        should_stop=None,
    ) -> BatchProductRunSummary:
        item_summaries: list[ProductBatchItemSummary] = []
        rules = None
        shared_assets = None
        for bundle in discover_product_inputs(batch_root):
            if should_stop is not None and should_stop():
                item_summaries.append(
                    ProductBatchItemSummary(product_name=bundle.product_name, input_root=bundle.input_root, error_message="STOP_REQUESTED")
                )
                continue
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
                    should_stop=should_stop,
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
