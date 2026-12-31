from __future__ import annotations

import csv
import json
import os
import re
import shutil
import sqlite3
import uuid
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import RLock, BoundedSemaphore
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from hashlib import sha256

from PIL import Image, ImageDraw, ImageFont

from .openai_image import generate_openai_image
from .ark_image import ArkImageRequestError, DEFAULT_ARK_IMAGE_SIZE, ArkImageConfig, generate_ark_image, validate_ark_image_config
from .asset_registry import AssetRegistry
from .batch import discover_product_inputs
from .bootstrap import bootstrap_workspace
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
    RuleSet,
    SelectionOptions,
)
from .planner import JobPlanner
from .prepare import PreparedInputBundle, prepare_product_folder
from .product_catalog import ProductCatalog
from .prompt_v6 import (
    IMAGEGEN_PROMPT_VERSION_V6,
    IMAGEGEN_PROMPT_VERSION_V63,
    PROMPT_VERSION_V63_KEY,
    PROMPT_VERSION_V6_KEY,
    append_series_scale_anchor,
    build_v6_prompt,
    is_v6_prompt_version,
    normalize_prompt_version,
)
from .rule_loader import RuleLoader
from .run_manager import RunManager
from .model_presets import (
    MODEL_REAL_PHOTO_NEGATIVE_PROMPT,
    MODEL_REAL_PHOTO_PROMPT,
    MODEL_REAL_PHOTO_STYLE_CONSTRAINTS,
    ModelPresetStore,
    normalize_model_pose_prompt,
)
from .model_body_profiles import model_body_profile_prompt
from .scene_presets import ScenePresetStore, import_recommended_scenes, _clean_scene_name
from .scene_access import reserve_new_scene_access
from .workflow import WorkflowAdapter
from .workflow_requirements import production_requirement_issues


_OPENAI_ACCOUNT_GATES_LOCK = RLock()
_OPENAI_ACCOUNT_GATES = {}
_SCENE_PRESET_CREATE_LOCK = RLock()

def _openai_account_gate(scope):
    with _OPENAI_ACCOUNT_GATES_LOCK:
        return _OPENAI_ACCOUNT_GATES.setdefault(scope, BoundedSemaphore(6))


OUTPUT_IMAGE_WIDTH = 2048
OUTPUT_IMAGE_HEIGHT = 2048
OUTPUT_IMAGE_SIZE_TEXT = f"{OUTPUT_IMAGE_WIDTH}x{OUTPUT_IMAGE_HEIGHT}px"
IMAGEGEN_PROMPT_VERSION = "worn-pose-fur-boundary-v5.1.5-20261009"
SIDE_PROPORTION_REQUIRED_BACK_MODELS = {"长毛腊肠"}
OUTPUT_COMPOSITION_POLICY = (
    "1:1 square high-resolution ecommerce image, dressed dog centered in the middle area, "
    "with natural in-scene breathing room on top, bottom, left and right, subject not filling the frame, "
    "crop-friendly composition, JPG output format, no watermark, no AI-generated label, no added border or frame"
)
GLOBAL_REAL_PHOTO_PROMPT = (
    "全局真实实拍要求：真实实物拍摄感；不要卡通、塑料、3D、油画或漫画感。"
    "宠物必须有真实宠物毛发，柔和哑光，有自然毛束、飞毛和轻微不均匀纹理；眼睛鼻子有实拍质感、轻微血丝/湿润/小瑕疵。"
    "姿势、体型和画面比例必须跟随同视角目标模特图；穿着参考图只负责衣服材质、质感、颜色、版型、图案和结构。"
)
GLOBAL_REAL_PHOTO_NEGATIVE_PROMPT = (
    "cartoon, illustration, anime, comic, oil painting, painterly, plastic pet, plush toy, CG dog, doll-like pet, "
    "waxy fur, fake fur, glowing fur, metallic fur shine, over-smoothed AI pet, synthetic repeated curls, "
    "plastic-looking fabric, painted-on fabric, rubbery clothing, wrong garment material, wrong garment color, "
    "pose changed from fixed model view, awkward pose, distorted anatomy, perfect glass eyes, toy eyes, flawless doll nose"
)


class PipelineService:
    def __init__(self) -> None:
        self.rule_loader = RuleLoader()
        self.catalog = ProductCatalog()
        self.registry = AssetRegistry()
        self.planner = JobPlanner()
        self.run_manager = RunManager()
        self._review_manifest_lock = RLock()

    def preload(self, config: AppConfig, input_root: Path, load_rules: bool = True):
        rules = self.rule_loader.load(config.general_rules_path, config.pipeline_rules_path) if load_rules else self._manual_ruleset()
        assets = self.registry.build_index(config.model_library_path, config.scene_library_path, input_root)
        return rules, assets

    def plan_jobs(
        self,
        config: AppConfig,
        input_root: Path,
        product_ref: str,
        selection: RenderSelection | None = None,
        output_root: Path | None = None,
        views: list[str] | None = None,
        use_folder_product: bool = False,
    ):
        rules, assets = self.preload(config, input_root, load_rules=not self._is_manual_scene_selection(selection))
        product = self.catalog.from_folder_name(product_ref) if use_folder_product else self.resolve_product(config, product_ref)
        jobs = self._plan_with_preloaded(config, product, rules, assets, selection=selection, output_root=output_root, views=views)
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
        views: list[str] | None = None,
    ):
        return self.planner.plan(
            product,
            rules,
            assets,
            output_root or config.output_root,
            selection=selection,
            views=views or self._load_workflow_views(config.workflow_template_path),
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

    @staticmethod
    def _is_manual_scene_selection(selection: RenderSelection | None) -> bool:
        return bool(selection and selection.scene_names)

    @staticmethod
    def _manual_ruleset() -> RuleSet:
        return RuleSet(
            naming_pattern="yyyymmdd-ai模特生成",
            retry_limit=1,
            dog_priority=[],
            allowed_cat_breeds=[],
            category_rules={},
        )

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
        self.build_scene_prompt_library(config)
        return preset

    def create_scene_preset_with_access(
        self,
        config: AppConfig,
        scene_name: str,
        category: str,
        note: str,
        image_paths: list[Path],
        *,
        access_scope: str,
        owner_user_id: int | None = None,
        owner_username: str = "",
        assignment_source: str = "admin",
        default_model_breed: str = "",
    ):
        """创建场景后立即锁定归属，再同步派生资料。

        即使后续 Prompt 资料库同步失败，已上传场景也不会被当成无主的共用场景。
        """
        with _SCENE_PRESET_CREATE_LOCK:
            clean_name = _clean_scene_name(scene_name)
            if not clean_name:
                raise ValueError("请填写场景名称。")
            if not image_paths:
                raise ValueError("请上传场景图片。")
            for image_path in image_paths:
                ScenePresetStore._validate_image(image_path)
            scene_id, access = reserve_new_scene_access(
                config.scene_library_path, clean_name, scope=access_scope,
                owner_user_id=owner_user_id, owner_username=owner_username,
                assignment_source=assignment_source,
            )
            preset = ScenePresetStore().create_from_reference(
                scene_root=config.scene_library_path,
                scene_name=scene_name,
                category=category,
                note=note,
                image_paths=image_paths,
                default_model_breed=default_model_breed,
                scene_id=scene_id,
            )
            self.build_scene_prompt_library(config)
            return preset, access

    def build_scene_prompt_library(self, config: AppConfig) -> None:
        """场景新增只同步场景资料，不读取或重写模特资料库。"""
        library_path = config.scene_library_path / "场景风格解析库.json"
        payload = self._read_library_payload(library_path, "scenes")
        for asset in self.registry.scan_scenes(config.scene_library_path):
            default_entry = self._default_scene_prompt_entry(asset)
            if asset.scene_id in payload:
                self._backfill_prompt_entry(payload[asset.scene_id], default_entry)
            else:
                payload[asset.scene_id] = default_entry
        library_path.parent.mkdir(parents=True, exist_ok=True)
        library_path.write_text(
            json.dumps({"scenes": payload}, ensure_ascii=False, indent=2), encoding="utf-8"
        )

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
        standing_front_image: Path | None = None,
        standing_side_image: Path | None = None,
        sitting_front_image: Path | None = None,
        sitting_side_image: Path | None = None,
        sitting_back_image: Path | None = None,
        overwrite: bool = False,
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
            standing_front_image=standing_front_image,
            standing_side_image=standing_side_image,
            sitting_front_image=sitting_front_image,
            sitting_side_image=sitting_side_image,
            sitting_back_image=sitting_back_image,
            overwrite=overwrite,
        )
        self.build_asset_prompt_libraries(config)
        self._upsert_asset_prompt(
            config.model_library_path / "模特风格解析库.json",
            "models",
            preset.model_id,
            positive_prompt=preset.positive_prompt,
            negative_prompt=preset.negative_prompt,
            style_constraints=self._model_preset_style_constraints(preset.note),
        )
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
        label: str = "",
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
        if label.strip():
            payload["label"] = label.strip()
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

    def permanently_delete_scene_preset(self, config: AppConfig, scene_name: str) -> bool:
        deleted = ScenePresetStore().permanently_delete(config.scene_library_path, scene_name)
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
        label: str = "",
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
        if label.strip():
            payload["label"] = label.strip()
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

        model_library_path.parent.mkdir(parents=True, exist_ok=True)
        scene_library_path.parent.mkdir(parents=True, exist_ok=True)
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
        include_missing_outputs: bool = True,
    ) -> OutputAuditReport:
        db_path = config.log_root / "runs.sqlite3"
        manifest_path = config.log_root / "review_manifest.json"
        items = self._load_audit_items(
            db_path,
            min_width=min_width,
            min_height=min_height,
            min_product_similarity=min_product_similarity,
            view_classifier=view_classifier,
            include_missing_outputs=include_missing_outputs,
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
                "model_id": item.model_id,
                "model_label": "",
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
        with self._review_manifest_lock:
            self._write_review_manifest_payload(report.manifest_path, payload)
        return report.manifest_path

    def _load_review_manifest_payload(self, manifest_path: Path) -> dict:
        if not manifest_path.exists():
            return {"summary": self._review_summary([]), "items": []}
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    def _write_review_manifest_payload(self, manifest_path: Path, payload: dict) -> None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        payload["summary"] = self._review_summary(payload.get("items", []))
        tmp_path = manifest_path.with_name(f".{manifest_path.name}.{uuid.uuid4().hex}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(manifest_path)

    def update_review_manifest_status(
        self,
        config: AppConfig,
        job_id: str,
        manual_status: str,
        note: str = "",
    ) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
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
            self._write_review_manifest_payload(manifest_path, payload)
        return manifest_path

    def update_review_manifest_quality_issues(
        self,
        config: AppConfig,
        job_id: str,
        quality_issues: list[str],
        note: str = "",
    ) -> Path:
        allowed = {
            "clothing_inconsistency",
            "body_pose_distortion",
            "fabric_material_mismatch",
            "product_detail",
            "garment_fit",
            "view_anchor",
            "garment_perspective",
            "pose_preserve_breed_swap",
            "model_identity",
            "scene_match",
            "location_hood",
            "location_collar",
            "location_chest",
            "location_back",
            "location_graphic",
            "location_fabric",
            "location_silhouette",
            "location_sleeve",
            "location_hem",
            "location_button",
            "location_d_ring",
        }
        normalized_issues = []
        for issue in quality_issues:
            value = str(issue).strip()
            if value not in allowed:
                raise ValueError(f"unsupported quality issue: {value}")
            if value not in normalized_issues:
                normalized_issues.append(value)

        manifest_path = config.log_root / "review_manifest.json"
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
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
            self._write_review_manifest_payload(manifest_path, payload)
        return manifest_path

    def delete_review_manifest_item(self, config: AppConfig, job_id: str) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
            original_items = payload.get("items", [])
            deleted_item = None
            items = []
            for item in original_items:
                if str(item.get("job_id", "")) == job_id:
                    deleted_item = item
                    continue
                items.append(item)
            if len(items) == len(original_items):
                raise KeyError(f"review item not found: {job_id}")
            output_path = Path(str(deleted_item.get("output_path", ""))) if deleted_item else None
            if output_path and output_path.exists() and output_path.is_file():
                output_path.unlink()
            payload["items"] = items
            self._write_review_manifest_payload(manifest_path, payload)
        return manifest_path

    def delete_all_review_manifest_items(self, config: AppConfig) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
            payload["items"] = []
            self._write_review_manifest_payload(manifest_path, payload)
        return manifest_path

    def export_review_manifest_csv(self, config: AppConfig, output_path: Path | None = None) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
            changed = self._backfill_review_manifest_payload(payload)
            if changed:
                self._write_review_manifest_payload(manifest_path, payload)
        output_path = output_path or (config.log_root / "review_manifest.csv")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fields = [
            "job_id",
            "product_name",
            "model_breed",
            "model_id",
            "model_label",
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
        model_id: str = "",
        model_label: str = "",
    ) -> Path:
        manifest_path = config.log_root / "review_manifest.json"
        output_path = output_path.expanduser()
        if not output_path.exists():
            raise FileNotFoundError(output_path)
        with Image.open(output_path) as image:
            width, height = image.size

        item = {
            "job_id": f"imagegen-{uuid.uuid4()}",
            "product_name": product_name,
            "scene_id": scene_id,
            "model_breed": model_breed,
            "model_id": model_id,
            "model_label": model_label,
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
        with self._review_manifest_lock:
            payload = self._load_review_manifest_payload(manifest_path)
            items = [existing for existing in payload.get("items", []) if str(existing.get("output_path", "")) != str(output_path)]
            items.insert(0, item)
            payload["items"] = items
            self._write_review_manifest_payload(manifest_path, payload)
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
        size_mismatches = [row for row in rows if (row.get("output_validation") or {}).get("status") == "size_mismatch"]
        missing_outputs = len(rows) - output_exists
        diagnostic_type = "complete"
        diagnostic_message = "图片已全部生成并已全部导入审核，可在输出审核查看。"
        if not rows:
            diagnostic_type = "package_empty"
            diagnostic_message = "还没有生成出图清单。"
        elif output_exists == 0:
            diagnostic_type = "model_generation_not_started"
            diagnostic_message = "出图任务已准备好，但还没有图片落到目标文件夹。请检查 AI 生图后台任务或点击补图。"
        elif missing_outputs > 0:
            diagnostic_type = "imagegen_pressure_or_partial_generation"
            diagnostic_message = (
                f"已有 {output_exists}/{len(rows)} 张落到目标文件夹，剩余 {missing_outputs} 张未落图。"
                "可以继续等待或只补生成缺失项。"
            )
        elif imported < output_exists:
            diagnostic_type = "pending_import"
            diagnostic_message = f"图片已全部生成，还有 {output_exists - imported} 张待导入审核。"
        if size_mismatches:
            diagnostic_type = "image_size_mismatch"
            diagnostic_message = f"图片尺寸不符 {len(size_mismatches)} 张，未计入成功；合格 {output_exists}/{len(rows)} 张。请联系管理员核查。"
        return {
            "size_mismatch_count": len(size_mismatches),
            "failed_items": [{"job_id": str(row.get("job_id", "")), "error": str((row.get("provider_billing") or {}).get("error", "图片尺寸不符"))} for row in size_mismatches],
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
                model_id=str(row.get("model_id", "")),
                model_label=str(row.get("model_label", "")),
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
        output_size: str | None = None,
        aspect_ratio: str | None = None,
    ) -> Path:
        jobs = self.plan_jobs(config, input_root, product_ref, selection=selection, output_root=output_root)
        if max_jobs is not None:
            jobs = jobs[:max_jobs]
        output_path = output_path or (config.log_root / "imagegen_jobs.jsonl")
        return self._write_imagegen_job_package(jobs, input_root, output_path, output_size=output_size, aspect_ratio=aspect_ratio)

    def export_imagegen_batch_job_package(
        self,
        config: AppConfig,
        batch_root: Path,
        output_path: Path | None = None,
        selection: RenderSelection | None = None,
        max_jobs: int | None = None,
        output_root: Path | None = None,
        selected_products: list[str] | None = None,
        output_size: str | None = None,
        aspect_ratio: str | None = None,
        views: list[str] | None = None,
        prompt_version: str | None = None,
    ) -> Path:
        package_items: list[tuple[object, Path]] = []
        selected = {name for name in selected_products or [] if name}
        for bundle in discover_product_inputs(batch_root):
            if selected and bundle.product_name not in selected:
                continue
            jobs = self.plan_jobs(
                config,
                bundle.input_root,
                bundle.product_name,
                selection=selection,
                output_root=output_root,
                views=views,
                use_folder_product=True,
            )
            for job in jobs:
                package_items.append((job, bundle.input_root))
                if max_jobs is not None and len(package_items) >= max_jobs:
                    break
            if max_jobs is not None and len(package_items) >= max_jobs:
                break
        output_path = output_path or (config.log_root / "imagegen_batch_jobs.jsonl")
        return self._write_imagegen_job_package_items(
            package_items,
            output_path,
            output_size=output_size,
            aspect_ratio=aspect_ratio,
            prompt_version=prompt_version,
        )

    def export_review_regeneration_imagegen_package(
        self,
        config: AppConfig,
        output_path: Path,
        output_root: Path | None = None,
        include_auto_failed: bool = False,
        max_items: int | None = None,
        output_size: str | None = None,
        aspect_ratio: str | None = None,
        review_payload: dict | None = None,
        prompt_version: str | None = None,
    ) -> Path:
        payload = review_payload or json.loads((config.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        requested_items = self._select_review_regeneration_items(
            payload,
            include_auto_failed=include_auto_failed,
            max_items=max_items,
        )
        package_items: list[tuple[object, Path]] = []
        for item in requested_items:
            input_root = Path(str(item.get("input_root", "")))
            if not input_root.exists():
                continue
            selection = RenderSelection(
                model_breed=self._review_item_model_selection_key(item),
                scene_names=[str(item.get("scene_id", ""))],
                allow_scene_aliases=True,
            )
            product_name = str(item.get("product_name", ""))
            try:
                self.resolve_product(config, product_name)
                use_folder_product = False
            except KeyError:
                # Uploaded products need not exist in the shared product catalog.
                use_folder_product = True
            planned = self.plan_jobs(
                config,
                input_root,
                product_name,
                selection=selection,
                output_root=output_root,
                views=[str(item.get("view", ""))],
                use_folder_product=use_folder_product,
            )
            for job in planned:
                if job.view == item.get("view") and self._same_review_model(job, item):
                    rerun_job = replace(job, output_path=self._review_regeneration_output_path(job.output_path, output_path))
                    package_items.append((rerun_job, input_root, item))
                    break
        return self._write_imagegen_job_package_items(
            package_items,
            output_path,
            output_size=output_size,
            aspect_ratio=aspect_ratio,
            prompt_version=prompt_version,
        )

    def generate_ark_images_from_package(
        self,
        config: AppConfig,
        package_path: Path,
        model: str,
        api_key: str,
        endpoint: str = "https://ark.cn-beijing.volces.com/api/v3/images/generations",
        size: str = DEFAULT_ARK_IMAGE_SIZE,
        timeout_seconds: float = 180.0,
        should_cancel=None,
        provider: str = "ark",
        account_scope: str = "",
    ) -> dict:
        if provider not in {"ark", "openai", "openai_official"}:
            raise ValueError("请选择有效的模型服务商。")
        if provider == "openai_official" and endpoint != "https://api.openai.com/v1/images/edits":
            raise ValueError("OpenAI 官方通道仅支持官方地址。")
        rows = self._read_imagegen_package(package_path)
        ark_config = ArkImageConfig(
            endpoint=endpoint,
            model=model,
            api_key=api_key,
            size=size,
            timeout_seconds=timeout_seconds,
        )
        config_error = validate_ark_image_config(ark_config)
        if config_error:
            raise ValueError(config_error)

        generated = 0
        skipped_existing = 0
        renamed_existing_outputs = 0
        cancelled = False
        failed_items: list[dict[str, str]] = []
        confirmed_images = 0
        risk_images = 0
        persist_lock = RLock()
        gate = _openai_account_gate(account_scope or "key:" + sha256(api_key.encode()).hexdigest()) if provider in {"openai", "openai_official"} else None
        def persist_rows():
            if provider not in {"openai", "openai_official"}:
                return self._write_imagegen_package_rows(package_path, rows)
            temporary = package_path.with_name(package_path.name + "." + uuid.uuid4().hex + ".tmp")
            temporary.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""), encoding="utf-8")
            temporary.replace(package_path)

        def _series_anchor_key(row: dict) -> tuple[str, str, str]:
            return (
                str(row.get("product_name", "")).strip(),
                str(row.get("model_label") or row.get("model_id") or row.get("model_breed") or "").strip(),
                str(row.get("scene_id", "")).strip(),
            )

        series_anchor_rows: dict[tuple[str, str, str], dict] = {}
        series_groups: dict[tuple[str, str, str], list[dict]] = {}
        for row in rows:
            if is_v6_prompt_version(row.get("prompt_version")):
                series_groups.setdefault(_series_anchor_key(row), []).append(row)
        for key, group_rows in series_groups.items():
            if len(group_rows) < 2:
                continue
            anchor = next((r for r in group_rows if str(r.get("view", "")).strip().lower() == "front"), group_rows[0])
            series_anchor_rows[key] = anchor

        def process_row(row):
            nonlocal generated, skipped_existing, cancelled, confirmed_images, risk_images
            if should_cancel and should_cancel():
                cancelled = True
                return
            output_path = Path(str(row.get("output_path", ""))).expanduser()
            if (row.get("output_validation") or {}).get("status") == "size_mismatch":
                with persist_lock:
                    failed_items.append({"job_id": str(row.get("job_id", "")), "output_path": str(output_path),
                                         "error": str((row.get("provider_billing") or {}).get("error", "图片尺寸不符，请联系管理员核查。"))})
                return
            if output_path.exists():
                with persist_lock:
                    skipped_existing += 1
                return
            ref_items = [item for item in row.get("reference_images", []) if str(item.get("path", "")).strip()]
            references = [Path(str(item.get("path", ""))).expanduser() for item in ref_items]
            garment_image_index = next(
                (idx for idx, item in enumerate(ref_items, start=1) if str(item.get("role", "")).strip() == "current_worn_reference"),
                2,
            )
            anchor_ref_path: Path | None = None
            anchor_view = "front"
            if is_v6_prompt_version(row.get("prompt_version")):
                anchor_row = series_anchor_rows.get(_series_anchor_key(row))
                if anchor_row is not None and anchor_row is not row:
                    candidate = Path(str(anchor_row.get("output_path", ""))).expanduser()
                    if candidate.is_file() and candidate not in references:
                        anchor_ref_path = candidate
                        anchor_view = str(anchor_row.get("view", "") or "front").strip().lower()
            missing_references = [str(path) for path in references if not path.exists()]
            if missing_references:
                with persist_lock:
                    row["provider_billing"] = {
                        "provider": provider,
                        "status": "confirmed_no_charge",
                        "request_id": "",
                        "confirmed_images": 0,
                        "risk_images": 0,
                        "error": "参考图不存在，生成请求未发送。",
                        "recorded_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    persist_rows()
                    failed_items.append(
                        {
                            "job_id": str(row.get("job_id", "")),
                            "output_path": str(output_path),
                            "error": "参考图不存在: " + "; ".join(missing_references),
                        }
                    )
                return
            try:
                row_size = self._ark_size_for_package_row(row, size, model=ark_config.model)
                row_config = replace(ark_config, size=row_size)
                row_config_error = validate_ark_image_config(row_config)
                if row_config_error:
                    raise ValueError(row_config_error)
                generate_image = generate_openai_image if provider in {"openai", "openai_official"} else generate_ark_image
                row_prompt = str(row.get("prompt", ""))
                if anchor_ref_path is not None:
                    references = [*references, anchor_ref_path]
                    row_prompt = append_series_scale_anchor(
                        row_prompt,
                        anchor_image_index=len(references),
                        anchor_view=anchor_view,
                        garment_image_index=garment_image_index,
                        target_view=str(row.get("view", "") or ""),
                        prompt_version=str(row.get("prompt_version") or ""),
                    )
                    row["series_scale_anchor"] = str(anchor_ref_path)
                if row_size and row_size != "2048x2048":
                    row_prompt = row_prompt.replace("2048x2048px", f"{row_size}px").replace("2048x2048", row_size)
                result = generate_image(
                    row_config,
                    prompt=row_prompt,
                    reference_images=references,
                    output_path=output_path,
                )
                with persist_lock:
                    result_generated_images = max(int(getattr(result, "generated_images", 1)), 1)
                    row["provider_billing"] = {
                        "provider": provider,
                        "model": str(getattr(row_config, "model", "")),
                        "input_images": len(references),
                        "output_size": str(row_size),
                        "status": "confirmed",
                        "request_id": str(getattr(result, "request_id", "")),
                        "confirmed_images": result_generated_images,
                        "usage": getattr(result, "usage", {}),
                        "risk_images": 0,
                        "recorded_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    confirmed_images += result_generated_images
                    generated += 1
                    persist_rows()
            except ArkImageRequestError as exc:
                with persist_lock:
                    if getattr(exc, "validation", None):
                        row["output_validation"] = exc.validation
                    risk_count = 1 if exc.uncertain_charge else 0
                    row["provider_billing"] = {
                        "provider": provider,
                        "model": str(getattr(ark_config, "model", "")),
                        "input_images": len(references),
                        "status": "uncertain" if exc.uncertain_charge else "confirmed_no_charge",
                        "request_id": exc.request_id,
                        "http_status": exc.status_code,
                        "confirmed_images": 0,
                        "risk_images": risk_count,
                        "error": str(exc),
                        "recorded_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    risk_images += risk_count
                    persist_rows()
                    failed_items.append(
                        {
                            "job_id": str(row.get("job_id", "")),
                            "output_path": str(output_path),
                            "error": str(exc),
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                with persist_lock:
                    row["provider_billing"] = {
                        "provider": provider,
                        "model": str(getattr(ark_config, "model", "")),
                        "input_images": len(references),
                        "status": "uncertain",
                        "request_id": "",
                        "confirmed_images": 0,
                        "risk_images": 1,
                        "error": str(exc),
                        "recorded_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    risk_images += 1
                    persist_rows()
                    failed_items.append(
                        {
                            "job_id": str(row.get("job_id", "")),
                            "output_path": str(output_path),
                            "error": str(exc),
                        }
                    )

        def run_row(row):
            nonlocal cancelled
            if gate is None:
                return process_row(row)
            while not gate.acquire(timeout=0.2):
                if should_cancel and should_cancel():
                    cancelled = True
                    return
            try:
                return process_row(row)
            finally:
                gate.release()

        def _run_batch_rows(batch_rows: list[dict]) -> None:
            nonlocal cancelled
            if not batch_rows:
                return
            if provider in {"openai", "openai_official"}:
                # Only six pending workers per batch; all batches share the account gate.
                with ThreadPoolExecutor(max_workers=6, thread_name_prefix="openai-image") as pool:
                    iterator = iter(batch_rows)
                    pending = set()
                    exhausted = False
                    while pending or not exhausted:
                        if should_cancel and should_cancel():
                            cancelled = True
                            exhausted = True
                        while not exhausted and len(pending) < 6:
                            try:
                                row = next(iterator)
                            except StopIteration:
                                exhausted = True
                                break
                            pending.add(pool.submit(run_row, row))
                        if pending:
                            done, pending = wait(pending, return_when=FIRST_COMPLETED)
                            for future in done:
                                future.result()
            else:
                for row in batch_rows:
                    if should_cancel and should_cancel():
                        cancelled = True
                        break
                    run_row(row)

        if series_anchor_rows:
            anchor_id_set = {id(anchor) for anchor in series_anchor_rows.values()}
            phase1_rows = [
                row for row in rows
                if (not is_v6_prompt_version(row.get("prompt_version")))
                or (_series_anchor_key(row) not in series_anchor_rows)
                or (id(row) in anchor_id_set)
            ]
            phase2_rows = [
                row for row in rows
                if is_v6_prompt_version(row.get("prompt_version"))
                and (_series_anchor_key(row) in series_anchor_rows)
                and (id(row) not in anchor_id_set)
            ]
            _run_batch_rows(phase1_rows)
            if not cancelled and not (should_cancel and should_cancel()):
                _run_batch_rows(phase2_rows)
        else:
            _run_batch_rows(rows)
        return {
            "package_path": str(package_path),
            "total": len(rows),
            "generated": generated,
            "skipped_existing": skipped_existing,
            "renamed_existing_outputs": renamed_existing_outputs,
            "cancelled": cancelled,
            "failed": len(failed_items),
            "confirmed_images": confirmed_images,
            "risk_images": risk_images,
            "failed_items": failed_items[:30],
        }

    @staticmethod
    def _next_ark_output_path(output_path: Path) -> Path:
        stamp = datetime.now().strftime("%H%M%S")
        candidate = output_path.with_name(f"{output_path.stem}-补图-{stamp}{output_path.suffix}")
        index = 2
        while candidate.exists():
            candidate = output_path.with_name(f"{output_path.stem}-补图-{stamp}-{index}{output_path.suffix}")
            index += 1
        return candidate

    SEEDREAM_55_ECONOMY_SIZES: dict[str, str] = {
        "1:1": "1600x1600",
        "3:4": "1392x1856",
        "4:3": "1856x1392",
        "9:16": "1200x2144",
        "16:9": "2144x1200",
    }

    @classmethod
    def _ark_size_for_package_row(cls, row: dict, fallback_size: str, *, model: str = "") -> str:
        width = row.get("output_width")
        height = row.get("output_height")
        base_size = (
            f"{width}x{height}"
            if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0
            else str(fallback_size or DEFAULT_ARK_IMAGE_SIZE)
        )
        if str(model or "").strip().lower() == "doubao-seedream-5-5-261028":
            ratio = str(row.get("output_aspect_ratio") or "").strip()
            if ratio in cls.SEEDREAM_55_ECONOMY_SIZES:
                return cls.SEEDREAM_55_ECONOMY_SIZES[ratio]
            if base_size == "2048x2048":
                return "1600x1600"
            if base_size == "1728x2304":
                return "1392x1856"
            if base_size == "2304x1728":
                return "1856x1392"
            if base_size == "1536x2736":
                return "1200x2144"
            if base_size == "2736x1536":
                return "2144x1200"
        return base_size

    @staticmethod
    def _write_imagegen_package_rows(package_path: Path, rows: list[dict]) -> None:
        package_path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )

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
        items = [
            item
            for item in payload.get("items", [])
            if item.get("generation_engine") == "imagegen"
            and item.get("review_status") == "approved"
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
            if item.get("review_status") != "approved":
                issues.append(f"REVIEW_STATUS_NOT_APPROVED:{index}:{item.get('review_status', '')}")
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

    def _write_imagegen_job_package(
        self,
        jobs,
        input_root: Path,
        output_path: Path,
        output_size: str | None = None,
        aspect_ratio: str | None = None,
        prompt_version: str | None = None,
    ) -> Path:
        return self._write_imagegen_job_package_items(
            [(job, input_root) for job in jobs],
            output_path,
            output_size=output_size,
            aspect_ratio=aspect_ratio,
            prompt_version=prompt_version,
        )

    def _write_imagegen_job_package_items(
        self,
        package_items: list[tuple],
        output_path: Path,
        output_size: str | None = None,
        aspect_ratio: str | None = None,
        prompt_version: str | None = None,
    ) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_spec = self._image_output_spec(output_size=output_size, aspect_ratio=aspect_ratio)
        lines = []
        for item in package_items:
            job, input_root, *rest = item
            review_item = rest[0] if rest else None
            lines.append(
                json.dumps(
                    self._imagegen_job_package_item(
                        job,
                        input_root,
                        review_item=review_item,
                        output_spec=output_spec,
                        prompt_version=prompt_version,
                    ),
                    ensure_ascii=False,
                )
            )
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return output_path

    @staticmethod
    def _review_regeneration_output_path(original_output_path: Path, package_output_path: Path) -> Path:
        batch_id = re.sub(r"[^0-9A-Za-z_-]+", "-", package_output_path.stem).strip("-") or "review-rerun"
        candidate = original_output_path.with_name(f"{original_output_path.stem}-重出-{batch_id}{original_output_path.suffix}")
        index = 2
        while candidate.exists():
            candidate = original_output_path.with_name(
                f"{original_output_path.stem}-重出-{batch_id}-{index}{original_output_path.suffix}"
            )
            index += 1
        return candidate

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
                model_breed=self._review_item_model_selection_key(item),
                scene_names=[str(item.get("scene_id", ""))],
                allow_scene_aliases=True,
            )
            planned = self.plan_jobs(config, input_root, str(item.get("product_name", "")), selection=selection)
            for job in planned:
                if job.view == item.get("view") and self._same_review_model(job, item):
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
            with self._review_manifest_lock:
                self.write_review_manifest(config, refreshed)
                new_payload = self._load_review_manifest_payload(manifest_path)
                for item in new_payload.get("items", []):
                    key = (item.get("product_name"), item.get("model_breed"), item.get("scene_id"), item.get("view"))
                    original_id = original_ids_by_job_key.get(key)
                    if original_id:
                        item["rerun_job_id"] = item.get("job_id", "")
                        item["job_id"] = original_id
                        item["previous_job_id"] = original_id
                self._write_review_manifest_payload(manifest_path, new_payload)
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
    def _review_item_model_selection_key(item: dict) -> str:
        return (
            str(item.get("model_id", "")).strip()
            or str(item.get("model_label", "")).strip()
            or PipelineService._model_label_from_output_path(item)
            or str(item.get("model_breed", "")).strip()
        )

    @staticmethod
    def _model_label_from_output_path(item: dict) -> str:
        output_path = Path(str(item.get("output_path", "")))
        parts = output_path.parts
        if len(parts) >= 2:
            return parts[-2]
        return ""

    @staticmethod
    def _same_review_model(job, item: dict) -> bool:
        model_id = str(item.get("model_id", "")).strip()
        model_label = str(item.get("model_label", "")).strip() or PipelineService._model_label_from_output_path(item)
        if model_id:
            return job.model_id == model_id
        if model_label:
            return model_label in {job.model_id, job.locked_params.get("model_label", ""), Path(str(job.output_path)).parent.name}
        return job.model_breed == item.get("model_breed")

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
            if "model_id" not in item:
                item["model_id"] = ""
                changed = True
            if "model_label" not in item:
                item["model_label"] = cls._model_label_from_output_path(item)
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
    def _imagegen_job_package_item(
        cls,
        job,
        input_root: Path,
        review_item: dict | None = None,
        output_spec: dict | None = None,
        prompt_version: str | None = None,
    ) -> dict:
        output_spec = output_spec or cls._image_output_spec()
        selected_prompt_version = normalize_prompt_version(prompt_version)
        use_v63 = selected_prompt_version == PROMPT_VERSION_V63_KEY
        use_v6 = selected_prompt_version in {PROMPT_VERSION_V6_KEY, PROMPT_VERSION_V63_KEY}
        product_anchor_view = cls._product_anchor_view_for_model_view(job.view)
        material_profile = cls._infer_material_profile(job, input_root)
        correction_prompt = cls._review_correction_prompt(review_item or {})
        species_terms = cls._species_prompt_terms(job)
        worn_reference_key, worn_reference_path = cls._current_worn_reference(job)
        prompt_summary = (
            f"$imagegen product-mockup, {job.product_name}, {job.scene_id}, "
            f"{job.model_breed}, model {job.view}, "
            f"use fixed_model_view for target {species_terms['en']} identity and body proportions, follow current_worn_reference for pose, camera angle and garment, and use the target scene as background only."
        )
        reference_images = [
            {"role": "fixed_model_view", "path": str(job.locked_params.get("model_view_reference") or job.locked_params.get("model_reference", ""))},
        ]
        side_proportion_path = cls._side_proportion_reference(job)
        if side_proportion_path:
            reference_images.append({"role": "fixed_model_side_proportion_view", "path": str(side_proportion_path)})
        reference_images.extend(
            [
                {"role": "current_worn_reference", "path": str(worn_reference_path)},
                {"role": "scene_background", "path": str(job.locked_params.get("scene_background", ""))},
            ]
        )
        legacy_prompt_text = cls._imagegen_prompt(
            job,
            reference_images,
            correction_prompt=correction_prompt,
            output_spec=output_spec,
            material_profile=material_profile,
            apply_v63_fixes=use_v63,
        )
        prompt_text = (
            build_v6_prompt(
                job,
                reference_images,
                correction_prompt=correction_prompt,
                output_spec=output_spec,
                legacy_prompt=legacy_prompt_text,
                prompt_version=selected_prompt_version,
            )
            if use_v6
            else legacy_prompt_text
        )
        return {
            "job_id": job.job_id,
            "generation_engine": "imagegen",
            "prompt_version": (
                IMAGEGEN_PROMPT_VERSION_V63
                if use_v63
                else (IMAGEGEN_PROMPT_VERSION_V6 if use_v6 else IMAGEGEN_PROMPT_VERSION)
            ),
            "output_width": output_spec["width"],
            "output_height": output_spec["height"],
            "output_aspect_ratio": output_spec["aspect_ratio"],
            "center_safe_composition": output_spec["center_safe_composition"],
            "composition_policy": output_spec["composition_policy"],
            "product_id": job.product_id,
            "product_name": job.product_name,
            "category": job.category,
            "subcategory": job.subcategory,
            "model_id": job.model_id,
            "model_breed": job.model_breed,
            "model_label": str(job.locked_params.get("model_label", "")),
            "model_view_reference_key": str(job.locked_params.get("model_view_reference_key", "")),
            "model_pose_anchor_warning_key": str(job.locked_params.get("model_pose_anchor_warning_key", "")),
            "model_pose_anchor_warning": str(job.locked_params.get("model_pose_anchor_warning", "")),
            "scene_id": job.scene_id,
            "view": job.view,
            "model_view": job.view,
            "product_anchor_view": product_anchor_view,
            "current_worn_reference_key": worn_reference_key,
            "input_root": str(input_root),
            "output_path": str(job.output_path),
            "prompt_summary": prompt_summary,
            "material_type": material_profile["material_type"],
            "material_source": material_profile["material_source"],
            "material_priority": "current_worn_reference_first",
            "composition_master": "current_worn_reference",
            "garment_lock": "structure_fit_and_surface",
            "material_prompt": material_profile["material_prompt"],
            "material_negative_prompt": material_profile["material_negative_prompt"],
            "prompt": prompt_text,
            "negative_prompt": str(job.locked_params.get("prompt_negative", "")),
            "reference_images": reference_images,
            "reference_roles": [item["role"] for item in reference_images],
            "import_command": cls._imagegen_import_command(job, input_root, prompt_summary, reference_images),
        }

    @staticmethod
    def _side_proportion_reference(job) -> Path | None:
        if str(getattr(job, "view", "") or "") != "back":
            return None
        labels = {
            str(job.locked_params.get("model_label", "") or "").strip(),
            str(getattr(job, "model_id", "") or "").strip(),
        }
        if not labels.intersection(SIDE_PROPORTION_REQUIRED_BACK_MODELS):
            return None
        raw_path = str(job.locked_params.get("model_side_reference", "") or "").strip()
        path = Path(raw_path).expanduser() if raw_path else None
        if path is None or not path.is_file():
            raise ValueError("长毛腊肠背面必须同时提供原始坐姿侧面图，用于锁定长背、短腿比例，已停止出图")
        return path

    @staticmethod
    def _current_worn_reference(job) -> tuple[str, Path]:
        reference_key = {"front": "model_front", "side": "model_side", "back": "model_back"}.get(str(job.view), "")
        reference_value = job.input_images.get(reference_key) if reference_key else None
        reference_path = Path(str(reference_value or "")).expanduser()
        if not reference_key or not reference_value or not reference_path.exists():
            view_label = {"front": "正面", "side": "侧面", "back": "背面"}.get(str(job.view), str(job.view))
            raise ValueError(f"当前{view_label}没有对应穿着参考图，已停止该角度生图")
        return reference_key, reference_path

    @staticmethod
    def _imagegen_prompt(
        job,
        reference_images: list[dict],
        correction_prompt: str = "",
        output_spec: dict | None = None,
        material_profile: dict | None = None,
        *,
        apply_v63_fixes: bool = True,
    ) -> str:
        output_spec = output_spec or PipelineService._image_output_spec()
        reference_map = PipelineService._imagegen_reference_map(reference_images)
        reference_numbers = {
            str(item.get("role", "")): f"Image {index}"
            for index, item in enumerate((item for item in reference_images if item.get("path")), start=1)
        }
        garment_image = reference_numbers.get("current_worn_reference", "Image 2")
        scene_image = reference_numbers.get("scene_background", "Image 3")
        side_proportion_image = reference_numbers.get("fixed_model_side_proportion_view", "")
        species_terms = PipelineService._species_prompt_terms(job)
        material_profile = material_profile or PipelineService._infer_material_profile(job, Path(str(job.input_images.get("model_front", "")).strip()).parent)
        material_lock = PipelineService._material_prompt_block(material_profile)
        scene_prompt = PipelineService._compact_prompt_context(
            job.locked_params.get("scene_positive_prompt", job.locked_params.get("scene_prompt", "")),
            limit=None,
        )
        model_prompt = PipelineService._compact_prompt_context(
            job.locked_params.get("model_positive_prompt", job.locked_params.get("model_prompt", "")),
            limit=None,
        )
        if model_prompt.startswith("统一真实实拍要求"):
            model_prompt = ""
        model_prompt = PipelineService._sanitize_model_prompt_for_species(model_prompt, job)
        model_prompt = model_prompt.replace("后续生成的姿势、体型和画面比例必须跟随当前同视角目标模特锚点；穿着参考图只负责衣服", "目标模特锚点只负责身份、毛色和体型比例；姿势、朝向和拍摄角度跟随当前同视角实拍穿着原图")
        if apply_v63_fixes:
            model_prompt = normalize_model_pose_prompt(model_prompt)
        product_constraints = PipelineService._compact_prompt_context(
            f"{job.locked_params.get('rule_focus', '')} {job.locked_params.get('rule_constraints', '')}",
            limit=None,
        )
        lighting_context = PipelineService._compact_prompt_context(
            f"{job.locked_params.get('rule_light', '')}; {job.locked_params.get('rule_elements', '')}; {job.locked_params.get('rule_visual_style', '')}",
            limit=None,
        )
        avoid_context = PipelineService._compact_negative_context(job.locked_params.get("scene_negative_prompt", ""), limit=None)
        is_cat = species_terms["en"] == "cat"
        mandatory_frame = (
            f"Output: {output_spec['size_text']}, strict {output_spec['aspect_ratio']} {output_spec['orientation']}, JPG. "
            "Keep Image 1 pet identity and body proportions; follow current_worn_reference pose, facing direction, camera angle and garment perspective."
        )
        canvas_rule = "No border/frame/mat/watermark/logo/signature/text overlay; scene extends naturally to image edges."
        natural_posture = PipelineService._pet_body_reference_guard(
            job,
            garment_image=garment_image,
            side_proportion_image=side_proportion_image,
        )
        real_fur_rule = "Real pet texture: photographed fur, matte strands, flyaway hairs, subtle color variation, real eyes/nose; not plush/CG/plastic/over-smoothed."
        reference_rule = "Use only current task references; never use history outputs, audit outputs, previous/next task images or old prompts."
        scene_scale_rule = (
            f"Background scale lock: adapt scene props, perspective and lighting around the unchanged Image 1 {species_terms['en']} body proportions in the current_worn_reference pose and camera angle; "
            "never change the worn-reference pose or shooting angle to fit the background."
        )
        if is_cat:
            avoid_context = PipelineService._compact_negative_context(job.locked_params.get("scene_negative_prompt", ""), limit=None)
            model_prompt = ""
            primary_request_rule = "Task: generate a real photographed cat apparel ecommerce image."
            product_metadata_rule = "Product metadata only; never infer garment graphics from names/folders/paths/SKU/scene words."
            center_rule = "Pose and camera authority: current_worn_reference alone controls posture, facing direction and shooting angle; fixed_model_view controls target identity, coat and anatomical proportions, never pose or camera."
            fabric_rule = f"Fabric: {garment_image} current_worn_reference is the visual source of truth for color, surface texture, thickness, sheen, print, cut, seams, stitch relief, wrinkles and gravity drape. Never replace a smooth sweatshirt surface with fuzzy fleece pile."
        else:
            primary_request_rule = "Task: generate a real photographed pet apparel ecommerce image."
            product_metadata_rule = "Product folder/name is tracking metadata only and is intentionally omitted. Never infer garment graphics from names, folders, paths, SKU or scene words."
            center_rule = "Pose and camera authority: current_worn_reference alone controls posture, facing direction and shooting angle; fixed_model_view controls target identity, coat and anatomical proportions, never pose or camera."
            fabric_rule = f"Fabric: {garment_image} current_worn_reference is the visual source of truth for color, surface texture, thickness, sheen, print, cut, seams, stitch relief, wrinkles and gravity drape. Never replace a smooth sweatshirt surface with fuzzy fleece pile."
        correction_section = (
            "[3. MANUAL REVIEW CORRECTION - apply after reference roles]\n" + correction_prompt
            if correction_prompt
            else ""
        )
        identity_isolation = PipelineService._garment_reference_identity_isolation_guard(
            job,
            garment_image=garment_image,
            side_proportion_image=side_proportion_image,
        )
        model_body_lock = model_body_profile_prompt(
            str(job.locked_params.get("model_label", "") or ""),
            str(getattr(job, "model_id", "") or ""),
            str(getattr(job, "view", "") or ""),
        )
        parts = [
            "Use case: product-mockup",
            "[1. TASK AND OUTPUT]",
            primary_request_rule,
            product_metadata_rule,
            mandatory_frame,
            center_rule,
            canvas_rule,
            "[2. REFERENCE PRIORITY - higher lines override lower lines]",
            reference_rule,
            reference_map,
            PipelineService._reference_conflict_resolution_rule(species_terms["en"]) if apply_v63_fixes else "",
            PipelineService._composition_master_guard(
                job,
                garment_image=garment_image,
                side_proportion_image=side_proportion_image,
            ),
            PipelineService._current_worn_view_rule(job.view, v63=apply_v63_fixes),
            f"{garment_image} current_worn_reference supplies garment, posture, facing direction and camera angle. Re-pose the Image 1 {species_terms['en']} accordingly while preserving target identity, coat and body proportions; never copy the source pet identity or body proportions.",
            f"{scene_image} scene_background supplies environment, props, light and atmosphere only. Replace the background behind the target pet posed according to current_worn_reference; it has zero authority over clothing, {species_terms['en']} identity, body proportions, pose, camera angle, framing or garment placement.",
            identity_isolation,
            "",
            correction_section,
            "[4. GARMENT FIDELITY]",
            fabric_rule,
            material_lock,
            PipelineService._product_detail_consistency_guard(job.view, job),
            PipelineService._visible_garment_structure_guard(job.view),
            PipelineService._garment_coverage_guard(job),
            PipelineService._shoulder_armhole_fit_guard(job, garment_image=garment_image),
            PipelineService._belly_construction_guard(job.view),
            PipelineService._hood_state_exclusivity_guard(job.view),
            PipelineService._d_ring_attachment_guard(job.view),
            f"Product constraints: {product_constraints}" if product_constraints else "",
            "[5. TARGET PET AND POSE]",
            PipelineService._side_proportion_body_guard(job, side_proportion_image=side_proportion_image),
            f"Subject: {job.model_breed}. Model view: {job.view}.",
            model_body_lock,
            ("Italian Greyhound garment fit: preserve the target long neck, narrow shoulders, deep chest and tucked waist while following the worn-reference pose and camera angle. Re-drape cloth around that anatomy; neckline, chest panel, shoulder seams and sleeves must form one continuous sewn garment. No chest or shoulder passing through cloth, floating sleeve, source-dog outline or invented gap. Preserve only the openings and exposed chest actually present in the same-view worn reference."
             if "意大利小灵缇" in {str(job.locked_params.get("model_label", "")), str(getattr(job, "model_id", "")), str(getattr(job, "model_breed", ""))} else ""),
            PipelineService._breed_identity_guard(job),
            f"Model constraints: {model_prompt}" if model_prompt else "",
            real_fur_rule,
            natural_posture,
            PipelineService._view_pose_quality_guard(job.view, job),
            "[6. SCENE, LIGHTING AND COMPOSITION]",
            PipelineService._same_pet_series_guard(job),
            f"Scene/backdrop: {scene_prompt or job.scene_id}",
            f"Lighting and composition: {lighting_context}" if lighting_context else "",
            scene_scale_rule,
            PipelineService._atmosphere_hero_composition_guard(job, scene_prompt),
            "[7. FINAL REJECTION CHECK]",
            f"Avoid: {avoid_context} cartoon/CG/plastic pet, wrong breed or identity, source-pet remnants, body/pose/scale drift, wrong garment material/color/coverage, pet fur or coat markings through opaque clothing, invented fur windows/transparency, extra limbs, invented or relocated garment graphics or text, scene/background elements copied onto garment, duplicate D-ring/hood, or removed side/back skirt hem.",
            f"Reject if Image 1 identity or anatomical proportions change, or current_worn_reference pose/camera perspective changes; if {garment_image} design/coverage changes; if pet fur or coat color appears inside solid garment panels; if any shoulder/armhole junction floats, splits or exposes an unintended fur gap; if opening the central belly removes the side or back skirt panels; or if D-ring count is wrong.",
        ]
        return "\n".join(part.strip() for part in parts if part.strip())

    @staticmethod
    def _reference_conflict_resolution_rule(species_en: str) -> str:
        return (
            "Conflict resolution when the references cannot all be satisfied at once (higher item wins): "
            f"1) Image 1 target {species_en} identity and anatomical proportions; "
            "2) current_worn_reference garment design: colors, materials, graphics, their panel positions and coverage relative to the neck, chest, belly, hips and legs; "
            "3) current_worn_reference posture, facing direction and camera angle; "
            "4) the literal 2D garment outline drawn around the source pet. "
            f"A lower item always yields: re-drape and re-fit the garment around the target {species_en} instead of reshaping the pet. "
            "If Image 1 shows a different sitting/standing posture than current_worn_reference, take only body proportions from Image 1 and rebuild the posture from current_worn_reference."
        )

    @staticmethod
    def _imagegen_reference_map(reference_images: list[dict]) -> str:
        active_roles = [str(item.get("role", "")).strip() for item in reference_images if item.get("path")]
        if not active_roles:
            return ""
        mapped = "; ".join(f"Image {index} = {role}" for index, role in enumerate(active_roles, start=1))
        return f"Reference image order: {mapped}. Use each image only for its assigned role."

    @staticmethod
    def _species_prompt_terms(job) -> dict[str, str]:
        species = str(getattr(job, "model_species", "") or "").strip().lower()
        if species == "cat":
            return {"en": "cat", "zh": "猫咪", "real_zh": "真猫"}
        return {"en": "dog", "zh": "狗狗", "real_zh": "真狗"}

    @staticmethod
    def _sanitize_model_prompt_for_species(text: str, job) -> str:
        clean = text.replace(
            "后续替换模特时姿势必须跟随真狗穿着参考图，动作和谐自然不诡异",
            "后续生成的姿势、体型和画面比例必须跟随当前同视角目标模特锚点；穿着参考图只负责衣服",
        ).replace(
            "后续替换模特时姿势必须跟随真猫穿着参考图，动作和谐自然不诡异",
            "后续生成的姿势、体型和画面比例必须跟随当前同视角目标猫咪模特锚点；穿着参考图只负责衣服",
        )
        if PipelineService._species_prompt_terms(job)["en"] != "cat":
            return clean
        replacements = {
            "真狗穿着参考图": "真猫穿着参考图",
            "狗狗姿势": "猫咪姿势",
            "狗狗朝向": "猫咪朝向",
            "真狗": "真猫",
            "狗狗": "猫咪",
        }
        for old, new in replacements.items():
            clean = clean.replace(old, new)
        return clean

    @staticmethod
    def _global_real_photo_prompt(job) -> str:
        terms = PipelineService._species_prompt_terms(job)
        return (
            "全局真实实拍要求：真实实物拍摄感；不要卡通、塑料、3D、油画或漫画感。"
            "宠物必须有真实宠物毛发，柔和哑光，有自然毛束、飞毛和轻微不均匀纹理；眼睛鼻子有实拍质感、轻微血丝/湿润/小瑕疵。"
            f"姿势、体型和画面比例必须跟随同视角目标{terms['zh']}模特图；穿着参考图只负责衣服，衣服材质、质感、颜色、版型、图案和结构保持一致。"
        )

    @staticmethod
    def _garment_reference_identity_isolation_guard(
        job,
        garment_image: str = "Image 2",
        side_proportion_image: str = "",
    ) -> str:
        terms = PipelineService._species_prompt_terms(job)
        proportion_rule = (
            f" {side_proportion_image} supplies only the same target dog's side-view body-length and leg-length proportions."
            if side_proportion_image
            else ""
        )
        return (
            f"Whole-pet isolation: Image 1 is the only source for target {terms['en']} identity, anatomy, fur and body proportions, not pose or camera. "
            f"{proportion_rule} {garment_image} controls clothing, pose and shooting angle; never retain or blend its source pet identity, fur or anatomical proportions."
            f" Source-fur boundary: in {garment_image}, hair emerging from the source pet's head, neck, collar edge, cuffs or hem belongs to that source animal, not to the garment. Do not turn it into a fur collar, trim, hood lining or clothing panel. Render exposed animal regions using Image 1 target fur only. Preserve genuine garment fleece, plush fabric and fur trim only where the worn reference clearly shows them attached to the garment; do not remove real clothing pile."
        )

    @staticmethod
    def _composition_master_guard(
        job,
        garment_image: str = "Image 2",
        side_proportion_image: str = "",
    ) -> str:
        terms = PipelineService._species_prompt_terms(job)
        proportion_rule = (
            f" {side_proportion_image} fixed_model_side_proportion_view is the immutable body-length ruler for the same target dog; "
            "transfer only its shoulder-to-hip length, low ground clearance and short-leg ratio into the current_worn_reference pose."
            if side_proportion_image
            else ""
        )
        return (
            f"Image 1 fixed_model_view is the immutable target {terms['en']} identity and body-proportion reference, not a pose or camera master. "
            f"Keep its identity and anatomical proportions; follow current_worn_reference posture, facing direction and shooting angle with natural joints and grounded paws.{proportion_rule} "
            f"Dress it with {garment_image} without reshaping the pet; {garment_image} controls garment structure, fit, surface, pose and camera angle."
        )

    @staticmethod
    def _pet_body_reference_guard(
        job,
        garment_image: str = "Image 2",
        side_proportion_image: str = "",
    ) -> str:
        terms = PipelineService._species_prompt_terms(job)
        if side_proportion_image:
            return (
                f"Pet lock: Image 1 controls the target {terms['en']} identity and anatomical proportions, not pose or camera; "
                f"{side_proportion_image} controls only the same dog's body-length and leg-length proportions; "
                f"{garment_image} supplies pose and camera angle without changing target identity or body proportions."
            )
        return (
            f"Pet lock: Image 1 alone controls the target {terms['en']} identity, coat and anatomical proportions, not pose or camera; "
            f"{garment_image} supplies posture, facing direction and shooting angle; adapt joints naturally without changing target anatomical proportions."
        )

    @staticmethod
    def _side_proportion_body_guard(job, side_proportion_image: str = "") -> str:
        if not side_proportion_image:
            return ""
        return (
            f"Dachshund length hard gate: {side_proportion_image} is the side-view proportion ruler. "
            "The visible back from rear neckline and shoulders to the tail base must read as distinctly long, not merely wide. "
            "Transfer its long shoulder-to-hip ratio, extremely short legs and low ground clearance into the current_worn_reference rear pose. "
            "Keep an elongated low torso and low pelvis; the garment must follow this long spine and cannot compress the body. "
            "Reject a round pear body, ball-shaped rump, short shoulder-to-hip distance, high upright cylinder, normal dog proportions "
            "or enlarged hips used as a substitute for body length."
        )

    @staticmethod
    def _same_pet_series_guard(job) -> str:
        terms = PipelineService._species_prompt_terms(job)
        return (
            f"Same-pet series: front, side and back are one continuous shoot of the exact same {terms['en']}. "
            "Keep target identity and anatomical proportions consistent; each view follows its own same-view current_worn_reference posture and camera angle."
        )

    @staticmethod
    def _important_view_mapping_guard(job) -> str:
        terms = PipelineService._species_prompt_terms(job)
        subject = terms["en"]
        if getattr(job, "view", "") == "front":
            return (
                f"Front mapping: {subject} faces camera; chest/front panel follows model_front only. "
                "If D-rings, leash holes, back patches or back prints appear only in back/side-back references, omit them completely from the front image."
            )
        if getattr(job, "view", "") == "back":
            return (
                f"Back mapping: {subject} faces away; back panel follows model_back. "
                "D-rings, leash holes, back patches and back prints stay on the back garment panel only."
            )
        if getattr(job, "view", "") == "side":
            return (
                f"Side mapping: {subject} side view follows model_side first. "
                "If the back panel is side-visible, borrow only the visible edge/partial placement from model_back; never move back details to belly, chest or outer shoulder."
            )
        return ""

    @staticmethod
    def _current_worn_view_rule(view: str, *, v63: bool = True) -> str:
        if not v63:
            if view == "front":
                return (
                    "Current view: front. Use current_worn_reference only for garment fit, chest/front closure, collar, sleeves, hem and visible print. "
                    "Do not infer D-rings, leash holes, back bows, back patches or back prints from an unseen angle."
                )
            if view == "back":
                return (
                    "Current view: back. Use current_worn_reference only for garment fit, print, D-ring, leash hole, hood back, spine line and hem. "
                    "Do not infer front details from an unseen angle."
                )
            if view == "side":
                return (
                    "Current view: side. Use current_worn_reference only for garment length, hem, sleeve opening, fit and details actually visible from this side. "
                    "Do not borrow, complete or relocate details from unseen front or back angles."
                )
            return "Current-view garment rule: follow current_worn_reference only."
        if view == "front":
            return (
                "Current view: front. Front garment details come from current_worn_reference: fit, chest/front closure, collar, sleeves, hem and visible print. "
                "Do not infer D-rings, leash holes, back bows, back patches or back prints from an unseen angle."
            )
        if view == "back":
            return (
                "Current view: back. Back garment details come from current_worn_reference: fit, print, D-ring, leash hole, hood back, spine line and hem. "
                "Do not infer front details from an unseen angle."
            )
        if view == "side":
            return (
                "Current view: side. Side garment details come from current_worn_reference: garment length, hem, sleeve opening, fit and details actually visible from this side. "
                "Do not borrow, complete or relocate details from unseen front or back angles."
            )
        return "Current-view garment rule: garment details come from current_worn_reference."

    @staticmethod
    def _garment_coverage_guard(job) -> str:
        terms = PipelineService._species_prompt_terms(job)
        rule = (
            "Garment coverage and fit lock: adapt the current_worn_reference garment to the unchanged target body while preserving its coverage ratios relative to the neck, shoulders, chest, flank, belly, hips, sleeves and hem. "
            f"Transferring the garment to the target {terms['en']} must not reshape the pet, shorten or raise the hem, enlarge side/belly openings, expose extra flank or change sleeve coverage. "
            "Keep the same visible coverage ratio and do not invent construction in hidden areas. "
            "Opaque garment lock: target-pet coat colors, markings and fur stay under solid cloth. Show fur only outside the garment or through openings visibly present in the same-view reference; never through or on garment panels. No invented fur windows, holes or transparency."
        )
        if terms["en"] == "cat":
            rule += (
                " Every body area legitimately exposed by the garment must belong to fixed_model_view and match the target cat's coat color and texture; "
                "never expose source-dog fur or use source-dog body shape to fill the side, belly or lower body."
            )
        return rule

    @staticmethod
    def _shoulder_armhole_fit_guard(job, garment_image: str = "Image 2") -> str:
        terms = PipelineService._species_prompt_terms(job)
        return (
            f"Shoulder and armhole fit lock: re-drape {garment_image} around the unchanged Image 1 {terms['en']} anatomy; preserve garment design and coverage, not the source pet's literal 2D shoulder outline. "
            "Neckline, both shoulder seams, armholes/sleeves, bodice and side panels form one continuous sewn surface following the target neck, shoulder and chest. "
            "Inspect the camera-right shoulder: no floating/doubled panel, triangular wedge, broken seam, unintended fur/skin gap, source-body remnant or body passing through cloth."
        )

    @staticmethod
    def _d_ring_attachment_guard(view: str) -> str:
        if view == "front":
            return ""
        common = (
            "D-ring single-object lock: first count the D-rings in the same-view worn reference. If none are visible, add none; if one is visible, reproduce one physical ring object only. "
            "Copy its garment-panel landmark, size, orientation and occlusion. It stays on its short tab on the rear-neckline garment body below the back neckline and hood-base seam, never on the hood, collar surface or pet fur. "
            "Occlusion states are mutually exclusive: show either one complete ring, one partial connected arc, or no ring. A partial arc is the only visible part of that same ring, so never also draw a complete ring or a second detached metal arc above the neckline. "
            "If hidden, reduce visibility instead of moving or duplicating it; all visible metal contours must belong to one connected object."
        )
        if view == "side":
            return common + " In side view, show it only if that same attachment point is naturally visible from the side."
        return common

    @staticmethod
    def _visible_garment_structure_guard(view: str) -> str:
        return (
            f"Visible-structure boundary for {view}: reproduce only garment construction actually visible in the same-view worn reference. "
            "Keep hidden or unphotographed areas hidden; never rotate, expose, complete or imagine an unseen underside, closure, opening, panel, strap or decoration from another view."
        )

    @staticmethod
    def _belly_construction_guard(view: str) -> str:
        return (
            "Pet belly construction lock: when the current angle shows the underside, inspect the same-view worn reference and preserve exactly the visible belly coverage, opening edge, cutout, connector strap and leg opening. "
            "For skirts, overalls and four-leg garments, pay special attention to these visible structures; never turn a pet skirt into a closed human-style full ring around the belly. "
            "Pet-dress three-part lock: the fitted upper bodice, the open central ventral belly and the flared side/back skirt are three separate required structures; one must never replace or erase another. "
            "For a dress, an open belly means only the central ventral underside is free for toileting. Keep every skirt lobe, pleat and hem segment that projects beside or behind the torso in current_worn_reference, including the visible skirt tail behind the front bodice. "
            "The side/back skirt starts at the reference waistline and continues around the hips with the same length, flare, overlap, side-to-back continuity and complete visible hem silhouette. It is a lower-body skirt, not a shoulder cape, sleeve flap, short jacket panel or peplum. "
            "Never solve belly opening by deleting, shortening, lifting or moving the side/back skirt upward. The final image must show both the empty central belly opening and the reference-matching side/back skirt at the same time. "
            "For half-body tops, do not invent or exaggerate a belly cutout. For homewear, preserve the belly-covering construction when shown. "
            "Garment type is only an observation cue: the same-view reference always wins. If the belly is not photographed from this angle, do not reveal, infer or complete it."
        )

    @staticmethod
    def _hood_state_exclusivity_guard(view: str) -> str:
        return (
            f"Hood-state lock for {view}: only the same-view worn reference decides whether an existing hood is worn up or resting down; never merge hood state from other views. "
            "If hood-up, show one hood on the head, no second collapsed hood on the back, and exactly one reference-matching set of attached ears/antlers. "
            "If hood-down, keep the pet head fully uncovered, show one hood resting at the back neck/back, no second face-framing hood, and keep its single accessory set attached to that resting hood. "
            "If no hood or no clear hood area is visible in the same-view reference, do not add, expose or guess one."
        )

    @staticmethod
    def _infer_material_profile(job, input_root: Path) -> dict[str, str]:
        fields = {
            "product_name": str(getattr(job, "product_name", "") or ""),
            "category": str(getattr(job, "category", "") or ""),
            "subcategory": str(getattr(job, "subcategory", "") or ""),
            "style": str((getattr(job, "locked_params", {}) or {}).get("style", "")),
            "rule_focus": str((getattr(job, "locked_params", {}) or {}).get("rule_focus", "")),
            "input_folder": input_root.name,
            "parent_folder": input_root.parent.name,
        }
        normalized = " ".join(fields.values()).lower()
        profiles = [
            {
                "material_type": "denim",
                "tokens": ["牛仔", "denim", "jean", "jeans", "水洗"],
                "material_prompt": (
                    "Denim requirements: visible diagonal twill weave, coarse cotton texture, uneven indigo wash in light blue, "
                    "white weft yarn flecks, wash abrasion at seams, matte thicker structured denim body, topstitching and needle holes, "
                    "real folded wrinkles and hem tension."
                ),
                "material_negative_prompt": (
                    "not smooth plain blue cotton, not dark generic jacket denim, not satin/plastic/fleece/glossy synthetic, "
                    "no missing twill weave, white weft flecks or topstitching"
                ),
            },
            {
                "material_type": "raincoat",
                "tokens": ["雨衣", "防水布", "涂层布", "raincoat", "waterproof", "poncho"],
                "material_prompt": (
                    "Raincoat fabric requirements: smooth water-resistant coated fabric, subtle nylon or polyester weave, "
                    "light controlled sheen, crisp waterproof seams, edge binding and slightly structured drape."
                ),
                "material_negative_prompt": "not fleece, not cotton hoodie fabric, not denim, not wool, no fuzzy pile, no absorbent brushed nap",
            },
            {
                "material_type": "organza",
                "tokens": ["欧根纱", "organza"],
                "material_prompt": (
                    "Organza requirements: sheer translucent crisp fabric, lightweight stiff body, fine plain weave, "
                    "airy layered edges and subtle dry sheen."
                ),
                "material_negative_prompt": "not lace, not cotton knit, not fleece, not opaque thick fabric, no soft limp drape",
            },
            {
                "material_type": "glass_gauze",
                "tokens": ["玻璃纱", "glass gauze", "glass organza"],
                "material_prompt": (
                    "Glass gauze requirements: very sheer glossy translucent gauze, crisp thin structure, light-reflecting fine yarns, "
                    "clear layered transparency and delicate edge stiffness."
                ),
                "material_negative_prompt": "not opaque cotton, not fleece, not lace holes, not matte heavy cloth, no thick plush texture",
            },
            {
                "material_type": "cotton_lace",
                "tokens": ["全棉花边", "棉花边", "cotton lace"],
                "material_prompt": (
                    "Cotton lace requirements: matte cotton openwork lace, embroidered floral or scalloped edge relief, "
                    "soft cotton thread texture and visible cutout holes."
                ),
                "material_negative_prompt": "not shiny polyester lace, not flat printed pattern, not fleece, not denim, no missing openwork holes",
            },
            {
                "material_type": "lace",
                "tokens": ["蕾丝", "lace"],
                "material_prompt": (
                    "Lace requirements: delicate openwork mesh, raised floral thread pattern, scalloped edges, "
                    "transparent holes and fine embroidery relief."
                ),
                "material_negative_prompt": "not flat printed lace, not solid cotton, not fleece, not denim, no missing mesh holes",
            },
            {
                "material_type": "chenille_sweater",
                "tokens": ["雪尼尔毛衣", "雪尼尔", "chenille"],
                "material_prompt": (
                    "Chenille sweater requirements: velvety fuzzy chenille yarn, plush raised pile, soft thick knit loops, "
                    "matte warm texture and rounded cozy folds."
                ),
                "material_negative_prompt": "not flat cotton knit, not acrylic smooth yarn, not denim, not raincoat, no glossy plastic surface",
            },
            {
                "material_type": "acrylic_sweater",
                "tokens": ["腈纶毛衣", "腈纶", "acrylic sweater", "acrylic knit"],
                "material_prompt": (
                    "Acrylic sweater requirements: wool-like synthetic knit yarn, clear knit stitches, light fuzzy halo, "
                    "elastic rib cuffs and warm soft sweater drape."
                ),
                "material_negative_prompt": "not fleece pile, not denim, not raincoat, not smooth flat cotton, no missing knit stitches",
            },
            {
                "material_type": "gauze",
                "tokens": ["纱", "薄纱", "网纱", "gauze", "tulle", "mesh"],
                "material_prompt": (
                    "Gauze requirements: lightweight sheer open-weave fabric, airy transparency, fine mesh texture, "
                    "soft layered edges and delicate see-through folds."
                ),
                "material_negative_prompt": "not opaque cotton, not fleece, not denim, not thick sweater knit, no flat solid fabric",
            },
            {
                "material_type": "sherpa_fleece",
                "tokens": ["羊羔绒", "sherpa", "borg", "teddy fleece"],
                "material_prompt": (
                    "Sherpa fleece requirements: curly looped pile, lamb-like raised clusters, thick plush volume, "
                    "matte woolly texture, soft rounded edge thickness and visible uneven pile depth."
                ),
                "material_negative_prompt": "not smooth fleece, not cotton, not plastic, no flattened pile, no glossy raincoat surface",
            },
            {
                "material_type": "polar_fleece",
                "tokens": ["摇粒绒", "polar fleece"],
                "material_prompt": (
                    "Polar fleece requirements: pebbled fuzzy fleece pile, lofted thermal texture, matte plush surface, "
                    "slightly uneven nap, soft thick folds and fuzzy seam edges."
                ),
                "material_negative_prompt": "not flat cotton, not denim, not raincoat, not shiny synthetic, no smooth painted surface",
            },
            {
                "material_type": "coral_fleece",
                "tokens": ["珊瑚绒", "coral fleece"],
                "material_prompt": (
                    "Coral fleece requirements: plush short pile, dense soft fuzzy nap, velour-like microfibers, "
                    "matte fluffy surface, rounded soft edges and visible pile direction changes."
                ),
                "material_negative_prompt": "not smooth cotton, not denim, not raincoat, not glossy plastic, no flat printed fabric look",
            },
            {
                "material_type": "flannel",
                "tokens": ["法兰绒", "flannel"],
                "material_prompt": (
                    "Flannel requirements: brushed fuzzy surface, soft warm cotton or wool-like nap, matte yarn texture, "
                    "gentle fuzzy edges and natural brushed-fabric folds."
                ),
                "material_negative_prompt": "not denim, not shiny synthetic, not raincoat coating, not smooth polyester, no plastic sheen",
            },
            {
                "material_type": "rib_knit",
                "tokens": ["螺纹", "罗纹", "rib knit", "ribbed", " rib "],
                "material_prompt": (
                    "Rib knit requirements: vertical rib channels, raised elastic ribs, knit stretch texture, "
                    "ribbed cuff/collar/hem grooves and soft cotton-knit shadows."
                ),
                "material_negative_prompt": "not flat smooth cotton, no missing rib grooves, no smooth painted stripes, not woven denim",
            },
            {
                "material_type": "sweatshirt_reference",
                "tokens": ["卫衣", "帽衫", "连帽", "绒布", "拉毛布", "毛圈布", "sweatshirt", "hoodie", "hooded", "brushed fleece", "french terry"],
                "material_prompt": (
                    "Reference-first sweatshirt construction: a sweatshirt/hoodie style name does not define the exterior surface. "
                    "Copy the exact visible surface from current_worn_reference; smooth athletic knit must stay smooth and must not become polar fleece, sherpa, coral fleece or long fuzzy pile. "
                    "self-fabric neck opening, self-fabric sleeve cuffs and self-fabric bottom hem by default. "
                    "Do not invent ribbed cuffs, ribbed collar or ribbed bottom hem unless current_worn_reference visibly shows rib knit. "
                    "Terms such as 毛圈布, 拉毛布 or 绒布 may describe the inside or base cloth and must not create a fuzzy exterior unless that pile is visibly present."
                ),
                "material_negative_prompt": "no automatic polar-fleece, sherpa, coral-fleece or fuzzy-pile exterior; no automatic ribbed cuffs/collar/hem; not denim, raincoat, satin, shiny nylon or plastic",
            },
        ]
        for profile in profiles:
            tokens = profile["tokens"]
            matched_sources = [key for key, value in fields.items() if any(token in f" {value.lower()} " for token in tokens)]
            if matched_sources or any(token in f" {normalized} " for token in tokens):
                return {
                    "material_type": profile["material_type"],
                    "material_source": ",".join(matched_sources or ["combined_product_context"]),
                    "material_prompt": profile["material_prompt"],
                    "material_negative_prompt": profile["material_negative_prompt"],
                }
        return {
            "material_type": "generic",
            "material_source": "",
            "material_prompt": "",
            "material_negative_prompt": "",
        }

    @staticmethod
    def _material_prompt_block(material_profile: dict) -> str:
        material_type = str(material_profile.get("material_type", "")).strip()
        material_prompt = str(material_profile.get("material_prompt", "")).strip()
        if not material_type or material_type == "generic" or not material_prompt:
            return ""
        material_negative = str(material_profile.get("material_negative_prompt", "")).strip()
        return (
            f"Material lock: {material_type}. "
            f"{material_prompt} Avoid: {material_negative}."
        )

    @staticmethod
    def _compact_prompt_context(value: object, *, limit: int | None) -> str:
        text = re.sub(r"\s+", " ", str(value or "")).strip()
        if not text:
            return ""
        banned_fragments = [
            "全局正向基础模板",
            "全局负面 Prompt",
            "+ 产品属性描述",
            "+ 正反面 / 侧面锚定规则",
            "+ 模特专属 Prompt",
            "+ 场景专属 Prompt",
            "+ 品类专项约束",
            "+ 光线、布景、构图、画面风格",
            "+ 全局负面 Prompt",
        ]
        for fragment in banned_fragments:
            text = text.replace(fragment, " ")
        text = re.sub(r"\s+", " ", text).strip(" ;；")
        if limit is None or len(text) <= limit:
            return text
        return text[:limit].rstrip(" ,，;；") + "..."

    @staticmethod
    def _compact_negative_context(value: object, *, limit: int | None = 360) -> str:
        text = PipelineService._compact_prompt_context(value, limit=limit)
        seen: set[str] = set()
        tokens: list[str] = []
        for token in re.split(r"[,，;；\n]+", text):
            cleaned = token.strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            tokens.append(cleaned)
        return ", ".join(tokens)

    @staticmethod
    def _concise_view_anchor_rules(view: str, job=None) -> str:
        terms = PipelineService._species_prompt_terms(job)
        common = f"model_view 是{terms['zh']}朝向；同视角目标模特图负责姿势、体型和画面比例；同向 model_front/model_side/model_back 真宠穿着图只负责服装穿法、颜色、结构、图案和材质。"
        if view == "front":
            return common + " 正面看到脸和胸前；胸前只允许同视角正面参考已有的纽扣、前襟或图案，背部 D 环、大图案、贴布不得移到胸前。"
        if view == "back":
            return common + f" 背面看不到脸，只看后脑勺和背部；背部图案、D 环、牵引孔属于背面，但{terms['zh']}姿势不得来自架子图。"
        if view == "side":
            return common + " 侧面保留侧身轮廓、衣长、袖口、下摆、前后片连接和侧向贴合关系，不要转成纯正面或纯背面。"
        return common

    @staticmethod
    def _atmosphere_hero_composition_guard(job, scene_prompt: str) -> str:
        scene_text = f"{job.scene_id} {scene_prompt}"
        atmosphere_tokens = ["圣诞", "万圣", "芭莎", "时尚", "纯色", "氛围感主图"]
        if not any(token in scene_text for token in atmosphere_tokens):
            return ""
        return (
            "Atmosphere background lock: extend the requested atmosphere only around the target pet in the current_worn_reference pose and camera angle. "
            "Never change the current_worn_reference posture or camera angle to reveal more background."
        )

    @staticmethod
    def _model_identity_reference_paths(job) -> list[str]:
        raw = str(job.locked_params.get("model_identity_references", "")).strip()
        if not raw:
            return []
        try:
            values = json.loads(raw)
        except json.JSONDecodeError:
            values = []
        paths: list[str] = []
        for value in values if isinstance(values, list) else []:
            path = str(value).strip()
            if path and path not in paths:
                paths.append(path)
        return paths[:8]

    @staticmethod
    def _breed_identity_guard(job) -> str:
        label = str(job.locked_params.get("model_label", "") or job.model_breed)
        breed = str(job.model_breed or label)
        label_text = f"{label} {breed} {getattr(job, 'model_id', '')}".lower()
        existing_model_guards = [
            (
                ("德文-奶油花",),
                "Devon Rex cream-patched cat guard: keep the same Devon Rex cat with oversized low-set ears, wedge face, big eyes, slender body, cream/black/white patches and a short close-lying wavy coat covering every exposed body region. Match fixed_model_view coat density; do not exaggerate thin areas into a hairless/Sphynx cat, large bare skin or shaved patches, and never turn it into a dog, fluffy long-haired cat or round-face cat.",
            ),
            (
                ("德文-白色",),
                "White Devon Rex cat guard: keep the same white Devon Rex cat with very large ears, wedge face, big eyes, slender body and a short close-lying wavy coat covering every exposed body region. Match fixed_model_view coat density; do not exaggerate thin areas into a hairless/Sphynx cat, large bare skin or shaved patches, and do not add dog traits, long fur, round Persian face or color patches.",
            ),
            (
                ("博美-俊杰造型",),
                "Pomeranian styled guard: keep the compact toy spitz body, fox-like face, small erect ears, plume tail and dense double coat grooming; do not make it a Samoyed, Spitz mix, long-legged dog or flat-coated puppy.",
            ),
            (
                ("博美-白色",),
                "White Pomeranian guard: keep a small white Pom with fox-like expression, erect ears, compact body, fluffy double coat and plume tail; do not enlarge it, flatten the coat or turn it into a Bichon or Samoyed.",
            ),
            (
                ("短毛吉娃娃",),
                "Short-coat Chihuahua guard: keep the tiny compact body, large upright ears, round bright eyes, short smooth coat and delicate legs; do not make it long-haired, puppy-plush, terrier-like or large-bodied.",
            ),
            (
                ("长毛吉娃娃",),
                "Long-coat Chihuahua guard: keep the tiny compact body, large upright ears, feathered ear/chest/tail hair and delicate toy-dog scale; do not remove the long coat or turn it into Pomeranian, Maltese or generic puppy.",
            ),
            (
                ("贵宾犬-泰迪造型",),
                "Brown Teddy Poodle guard: keep the brown curly-coated toy poodle body, teddy grooming, rounded muzzle, compact legs and same haircut; do not change coat color, scale, face type or make it Maltese/Bichon.",
            ),
            (
                ("佩奇",),
                "Peiqi Bichon guard: keep the same small white Bichon with round cotton-ball head, white rounded ears, black eyes/nose, compact 2-3kg body and soft curly coat; do not change haircut, size or breed, and do not create black round ears or cartoon round mouse-like ears.",
            ),
            (
                ("奶油色法斗",),
                "Cream French Bulldog guard: keep the cream Frenchie with bat ears, short muzzle, broad chest, compact muscular low body and sturdy legs; do not make it long-bodied, slim, tall-eared terrier or puppy-like.",
            ),
            (
                ("约克夏",),
                "Yorkshire Terrier guard: keep the small Yorkie with silky tan/gold face and legs, darker steel-gray body coat, fine long fur, compact toy build and alert ears; do not make it schnauzer, dachshund or poodle.",
            ),
            (
                ("短毛腊肠",),
                "Short-haired Dachshund guard: keep the long low body, short legs, deep chest, long muzzle, drooping ears and smooth close shiny coat; do not make legs long, body square or coat fluffy.",
            ),
            (
                ("长毛腊肠",),
                "Long-haired Dachshund guard: keep the long low body, short legs, deep chest, long muzzle, drooping ears and feathering on ears/chest/tail; do not make it short-haired, tall, square-bodied or corgi-like.",
            ),
            (
                ("西施犬",),
                "Shih Tzu guard: keep the compact small body, short muzzle, round dark eyes, soft drooping ears and naturally long silky coat with real strand texture; do not make it plush, poodle, Maltese or CGI-smooth. "
                "When clothed, long fur may remain visible only on the exposed head, ears, legs, tail and outside the exact garment boundaries shown by current_worn_reference. "
                "Every opaque back panel must stay complete, continuous and fur-free: never expose, paint, overlay or thread fur across cloth, graphics, seams, D-rings or the hood. "
                "Show the Shih Tzu body outline through garment fit and drape, never by opening fur gaps. A feathered tail may touch or cross the garment only when the same-view worn reference clearly shows that placement; otherwise keep it outside the garment silhouette or naturally hidden.",
            ),
            (
                ("西高地",),
                "Westie guard: keep the compact white terrier body, bright white harsh double coat, round dark eyes, black nose, small erect ears and sturdy short legs; do not make it Maltese, Bichon or soft toy dog.",
            ),
            (
                ("贵宾-白色",),
                "White Poodle guard: keep the white curly-coated toy poodle body, defined grooming silhouette, curly ears/topline and slim elegant legs; do not change into Maltese, Bichon, straight coat or different haircut.",
            ),
            (
                ("马尔泰",),
                "Maltipoo guard: keep the small Maltese-Poodle mix look with soft wavy/curly light coat, round gentle face, compact toy body and fluffy ears; do not make it pure Poodle, Bichon or long straight Maltese.",
            ),
            (
                ("雪纳瑞-女孩",),
                "Female Schnauzer guard: keep the compact square body, wiry eyebrows, beard, muzzle shape, folded/alert ears and salt-pepper texture; keep the softer girl styling without turning it into poodle or Maltese.",
            ),
            (
                ("雪纳瑞-帅气",),
                "Handsome Schnauzer guard: keep the square compact body, strong beard, wiry brows, sharp muzzle, salt-pepper coat and sturdy terrier stance; do not soften into fluffy poodle/Maltese or change beard shape.",
            ),
            (
                ("马尔济斯 -长耳朵", "马尔济斯-长耳朵"),
                "Long-ear Maltese guard: keep the tiny white Maltese with long silky ear hair, delicate face, black eyes/nose and soft straight white coat; do not make it curly Bichon/Poodle or short-eared puppy.",
            ),
            (
                ("马尔济斯-短耳",),
                "Short-ear Maltese guard: keep the tiny white Maltese with short rounded ear styling, delicate face, black eyes/nose and soft silky white coat; do not lengthen ears or turn it into Bichon/Poodle.",
            ),
        ]
        for tokens, guard in existing_model_guards:
            if any(token.lower() in label_text for token in tokens):
                return guard
        if "腊肠" in label or "腊肠" in breed or "dachshund" in label.lower() or "dachshund" in breed.lower():
            text = (
                "Dachshund body guard: keep a long low body, short legs, elongated back and grounded side profile; "
                "do not shrink into a generic puppy or tall compact dog."
            )
            if getattr(job, "view", "") in {"side", "back"}:
                text += (
                    " For side/back, preserve the sitting, crouched or low posture and body proportions shown by fixed_model_view; "
                    "never copy source-pet pose or body geometry from current_worn_reference."
                )
            return text
        if "法斗" in label or "法斗" in breed or "法国斗牛" in label or "法国斗牛" in breed or "french" in label.lower() or "french" in breed.lower():
            return (
                "French Bulldog body guard: keep a compact muscular low body, broad chest, short muzzle, bat ears and sturdy legs; "
                "do not make it long-bodied, tall, slim or puppy-like."
            )
        if "马尔济斯" in label or "马尔济斯" in breed or "maltese" in label.lower() or "maltese" in breed.lower():
            return (
                "Maltese body guard: keep a small white toy-dog body with soft silky white coat and delicate face; "
                "do not turn it into a Bichon, poodle or plastic plush dog."
            )
        if "雪纳瑞" in label or "雪纳瑞" in breed or "schnauzer" in label.lower() or "schnauzer" in breed.lower():
            return (
                "Schnauzer body guard: keep square compact body, wiry eyebrows, beard and muzzle shape; "
                "do not soften it into a poodle, Maltese or generic fluffy dog."
            )
        if "贵宾" in label or "贵宾" in breed or "泰迪" in label or "泰迪" in breed or "poodle" in label.lower() or "poodle" in breed.lower():
            return (
                "Poodle/Teddy body guard: keep the same curly-coated toy body, grooming silhouette, head shape and leg length from fixed_model_view; "
                "do not change scale, haircut or face type between views."
            )
        if "约克" in label or "约克" in breed:
            return (
                "Yorkshire Terrier identity guard: keep the same small Yorkie model with silky long tan/gold face and legs, "
                "darker steel-gray back/body coat, compact toy-dog build, small head, natural ears and fine silky fur. "
                "Do not turn it into a dachshund, schnauzer, poodle, terrier mix, large dog, short-haired dog or different-colored dog."
            )
        if "比熊" in label or "比熊" in breed:
            return (
                "Bichon Frise identity guard: keep the same white Bichon model with round fluffy cotton-ball head, black round eyes, "
                "black nose, compact small body, short legs and soft curly white coat. Do not turn it into a poodle, Maltese, Samoyed, "
                "different face shape, different coat color or a different Bichon each image."
            )
        if "西施" in label or "西施" in breed:
            return (
                "Shih Tzu identity guard: keep the same real Shih Tzu model with compact small body, short muzzle, round dark eyes, "
                "soft drooping ears and naturally groomed long silky fur. Fur must show real strand texture, slight unevenness and matte softness; "
                "do not make it look like a plush toy, CGI dog, doll, plastic fur, glowing fur or overly smooth synthetic hair. "
                "When clothed, preserve that long-fur identity only on body regions visibly outside the same-view garment boundary. "
                "Keep every opaque back panel complete, continuous and fur-free; no fur may appear on or through cloth, graphics, seams, D-rings or the hood. "
                "Use garment fit and drape to show the body outline instead of exposing fur gaps. The feathered tail may cross the garment only when the same-view worn reference clearly does so; otherwise keep it outside the garment silhouette or naturally hidden."
            )
        if "德文" in label or "德文" in breed or "devon" in label.lower() or "devon" in breed.lower():
            return (
                "Devon Rex cat identity guard: keep the same black-and-white cream patched Devon Rex cat with very large ears, "
                "wedge small face, big eyes, slender body and a short close-lying wavy coat covering the body. "
                "Match the exact black/white coat pattern and natural coat density from fixed_model_view on every exposed region. "
                "Do not exaggerate naturally thin areas into a hairless/Sphynx cat, large bare pink skin, shaved patches or bald chest/belly; "
                "do not turn it into a white dog, fluffy long-haired cat, generic short-hair cat, plush toy, round-face cat or different-colored cat."
            )
        return ""

    @staticmethod
    def _view_pose_quality_guard(view: str, job=None) -> str:
        terms = PipelineService._species_prompt_terms(job)
        subject = terms["en"]
        label = f"{getattr(job, 'model_breed', '')} {getattr(job, 'model_id', '')} {getattr(job, 'locked_params', {}).get('model_label', '') if job else ''}".lower()
        side_subject = "dachshund" if "腊肠" in label or "dachshund" in label else subject
        if view == "back":
            if subject == "cat":
                return (
                    "Back-view pose quality: follow current_worn_reference posture with natural quadruped cat anatomy, coherent spine/hips/legs and grounded paws. "
                    "If sitting, keep its angle; never use a stiff human-upright or hind-leg stance. "
                    "Keep graphics, patches and D-rings fixed to the same visible garment panel; no slide to side/chest, twist or duplicate limbs."
                )
            return (
                "Back-view pose quality: follow current_worn_reference posture while preserving fixed_model_view anatomical proportions. "
                "Keep natural quadruped anatomy, a gently sloped spine, coherent hips/legs and grounded paws. "
                "If sitting, keep the same slight forward lean; never human-upright, hind-leg standing or stiff vertical torso. "
                "Keep graphics, text, patches and D-rings fixed to the same visible garment panel; no slide to side/chest, twist, collapse or duplicate limbs."
            )
        if view == "side":
            return (
                "Side-view pose quality: follow current_worn_reference posture with grounded paws, believable leg weight, a natural side profile and level or gently sloped body line. "
                f"If current_worn_reference sits or crouches, preserve it; never convert it into a standing side-profile {side_subject}. "
                "Keep visible graphics in the same panel position; never slide them onto the belly or across the spine. "
                "No half-squat, stiff vertical sit, stretched/shrunken body or impossible bend."
            )
        return ""

    @staticmethod
    def _product_detail_consistency_guard(view: str, job=None) -> str:
        placement_lock = (
            " Preserve each visible graphic, text, embroidery, patch and applique on the same garment panel, with the same relative distances to neckline, sleeve opening, hem and center line, "
            "the same size ratio and direction; allow only natural perspective deformation caused by the target body."
        )
        if view == "front":
            return (
                "Same-view product detail lock: front/chest copies only current_worn_reference; do not invent, duplicate, enlarge, move or add graphics. "
                "If same-view front is plain or only buttons/opening, keep it plain. "
                "Back bows, back ornaments, D-rings, leash holes, back patches and back prints must never move onto the chest, belly or shoulder. "
                "Scene props or themes such as pumpkins, ghosts or spider webs never migrate onto clothing."
                + placement_lock
            )
        if view == "back":
            if PipelineService._species_prompt_terms(job)["en"] == "cat":
                return (
                    "Same-view product detail lock: back panel copies only current_worn_reference; do not invent, duplicate, move or add graphics, D-rings, seams, text or patches. "
                    "Preserve worn wrinkles, folds and hem tension; no smooth pasted panel or scene props on clothing."
                    + placement_lock
                )
            return (
                "Same-view product detail lock: back panel copies only current_worn_reference; do not invent, duplicate, enlarge, move or add graphics, D-rings, seams, text, embroidery or patches. "
                "Preserve worn wrinkles, folds, hem tension and compression; never place scene props on clothing."
                + placement_lock
            )
        if view == "side":
            return (
                "Same-view product detail lock: side panel copies only current_worn_reference and only details visible in that side image. "
                "Do not borrow unseen back/front details; do not invent, duplicate, enlarge, move or add graphics, sleeve details, text or patches; never place scene props on clothing."
                + placement_lock
            )
        return (
            "Same-view product detail lock: copy only garment elements visible in current_worn_reference. "
            "Do not invent or duplicate garment graphics, and never move scene props onto clothing."
            + placement_lock
        )

    @staticmethod
    def _review_correction_prompt(review_item: dict) -> str:
        quality_issues = [str(issue) for issue in review_item.get("quality_issues", [])]
        note = str(review_item.get("review_note", "")).strip()
        if not quality_issues and not note:
            return ""
        labels = {
            "clothing_inconsistency": "衣服不一致：修正多出、缺失、错位或被替换的产品元素。",
            "body_pose_distortion": "动作扭曲：狗狗姿势、四肢、身体比例和站立受力要自然。",
            "fabric_material_mismatch": "面料不一致：保持参考图的织物厚度、纹理、光泽、缝线和褶皱。",
            "product_detail": "产品细节错误：核对颜色、图案、扣子、贴布、D 环、袖口、领口和下摆。",
            "garment_fit": "穿着不合理：服装要贴合身体，领口、袖口、胸腹和背线位置自然。",
            "view_anchor": "视角锚定错误：按宠物朝向匹配同向真宠穿着图，只以 model_front/model_side/model_back 为服装锚点。",
            "garment_perspective": "衣服透视错误：服装必须跟随狗狗身体转向、肩颈弧度、背线和侧身曲面；不要把背面图案平刷到侧面或正面。",
            "pose_preserve_breed_swap": "重出姿势要求：以同向实拍穿着图确定姿势、朝向、拍摄角度和衣服透视；目标模特图只确定身份、毛色和体型比例。",
            "model_identity": "模特不一致：保持目标模特品种、体型、毛色、脸部和身体比例。",
            "scene_match": "场景不一致：严格使用所选场景的背景、光线、色调和道具。",
        }
        locations = {
            "location_hood": "帽子",
            "location_collar": "领子",
            "location_chest": "胸前",
            "location_back": "背后",
            "location_graphic": "图形",
            "location_fabric": "面料",
            "location_silhouette": "版型",
            "location_sleeve": "袖口",
            "location_hem": "下摆",
            "location_button": "扣子",
            "location_d_ring": "D 环",
        }
        issue_text = [labels[issue] for issue in quality_issues if issue in labels]
        location_text = [locations[issue] for issue in quality_issues if issue in locations]
        parts = [
            "Review correction directives for this replacement image:",
            "Previous output failed manual review. Do not repeat the previous failed result or make only tiny cosmetic changes.",
            "Regenerate from the original product/model/scene references and visibly fix the marked problem areas.",
            "Fix only the manually marked audit problems; keep correct product, dog model, scene, view and composition unchanged.",
        ]
        if issue_text:
            parts.append("Marked problem types: " + "；".join(issue_text))
        if location_text:
            parts.append(
                "Marked locations to inspect first: "
                + "、".join(location_text)
                + "。优先修正这些位置的一致性、透视、材质和结构。"
            )
        pose_sensitive_issues = {"garment_fit", "garment_perspective", "body_pose_distortion", "pose_preserve_breed_swap", "view_anchor"}
        if pose_sensitive_issues.intersection(quality_issues) or any(token in note for token in ["坐姿", "站姿", "姿势", "动作", "侧面"]):
            parts.append(
                "Manual pose correction: current_worn_reference controls posture, facing direction and camera angle; fixed_model_view controls identity, coat and anatomical proportions. Follow the worn-reference pose while keeping natural target joints and body proportions."
            )
        graphic_sensitive_issues = {"location_back", "location_graphic", "location_d_ring", "product_detail", "clothing_inconsistency", "garment_perspective"}
        if graphic_sensitive_issues.intersection(quality_issues) or any(token in note for token in ["图案", "错位", "背", "d ring", "d-ring"]):
            parts.append(
                "Manual graphic placement correction: visible graphics, text, patches and D-rings must stay locked to the same garment panel and relative landmarks from current_worn_reference; do not slide, stretch, rotate or wrap them onto another panel."
            )
        if note:
            parts.append(f"Manual audit note: {note}")
        return "\n".join(parts)

    @staticmethod
    def _imagegen_view_conflict_guard(view: str, job=None) -> str:
        if view != "front":
            return ""
        terms = PipelineService._species_prompt_terms(job)
        subject = terms["en"]
        return (
            f"Front conflict guard: model_front has final authority for the {subject}'s chest/front garment panel. "
            "Do not place back-panel graphics on chest/front, including ghost, pumpkin, spider web, large back letter, D-ring. "
            "背部大图案不得出现在胸前；D 环、背部贴布、鬼魂、南瓜、蜘蛛网不得移到正面胸腹。"
        )

    @staticmethod
    def _product_anchor_view_for_model_view(model_view: str) -> str:
        return {
            "front": "front",
            "back": "back",
            "side": "side",
        }.get(model_view, model_view)

    @staticmethod
    def _view_sort_key(view: str) -> int:
        return {"front": 0, "back": 1, "side": 2}.get(view, 99)

    @staticmethod
    def _safe_delivery_name(value: str) -> str:
        normalized = re.sub(r"[\\/:*?\"<>|\s]+", "-", value.strip())
        return normalized.strip("-") or "item"

    @classmethod
    def _delivery_reference_images(cls, review_item: dict, view: str) -> list[str]:
        references = [str(path) for path in review_item.get("reference_images", []) if str(path).strip()]
        if references:
            return references
        input_root = Path(str(review_item.get("input_root", "")))
        fallback_paths = [
            input_root / f"model_{view}.png",
            input_root / "model_front.png",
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
                    "- 正反面映射：dog front -> product front；dog back -> product back；dog side -> product side",
                    "- 审核状态：交付源图均来自已人工通过的 $imagegen 审核记录",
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
        return ""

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
            "positive_prompt": (
                f"固定{asset.breed}{species_label}模特，{asset.label}，参考图 {asset.reference_image.name}，"
                f"商业宠物服饰电商摄影质感；{MODEL_REAL_PHOTO_PROMPT}"
            ),
            "negative_prompt": (
                "禁止换脸、改变品种、改变毛色、改变体型、身份漂移、五官变形、wrong breed, inconsistent identity, "
                f"{MODEL_REAL_PHOTO_NEGATIVE_PROMPT}"
            ),
            "style_constraints": (
                f"固定同一只{asset.breed}模特身份，保持五官、体型、毛发颜色、腿长比例和面部特征稳定，不改变品种；"
                f"{MODEL_REAL_PHOTO_STYLE_CONSTRAINTS}"
            ),
        }

    @staticmethod
    def _default_scene_prompt_entry(asset) -> dict[str, str]:
        return {
            "positive_prompt": f"{asset.label}场景，参考背景 {asset.background_image.name}，商业宠物服饰电商摄影构图",
            "negative_prompt": "禁止背景漂移、杂乱道具、光线突变、遮挡服装、主体喧宾夺主、inconsistent background",
            "style_constraints": "保持场景光线、色调、布景和构图稳定，不新增无关道具，不遮挡服装细节",
        }

    @staticmethod
    def _model_preset_style_constraints(note: str = "") -> str:
        parts = [note.strip(), MODEL_REAL_PHOTO_STYLE_CONSTRAINTS]
        return "；".join(part for part in parts if part)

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
        include_missing_outputs: bool = True,
    ) -> list[OutputAuditItem]:
        if not db_path.exists():
            return []
        connection = sqlite3.connect(db_path)
        try:
            rows = connection.execute(
                """
                SELECT job_id, product_name, scene_id, model_breed, model_id, view, output_path, input_root, status
                FROM run_logs
                WHERE NOT (product_name = '' AND model_breed = '' AND view = '' AND output_path = '')
                ORDER BY product_name, scene_id, view, job_id
                """
            ).fetchall()
        finally:
            connection.close()
        deduped_rows = {}
        for row in rows:
            product_name, scene_id, model_breed, model_id, view = str(row[1]), str(row[2]), str(row[3]), str(row[4]), str(row[5])
            dedupe_key = (product_name, model_id or model_breed, scene_id, view)
            existing = deduped_rows.get(dedupe_key)
            if existing is None or (not str(existing[7] or "") and str(row[7] or "")):
                deduped_rows[dedupe_key] = row
        items = [
            PipelineService._audit_row(
                row,
                min_width=min_width,
                min_height=min_height,
                min_product_similarity=min_product_similarity,
                view_classifier=view_classifier,
            )
            for row in deduped_rows.values()
        ]
        if not include_missing_outputs:
            items = [item for item in items if item.output_path.exists() and item.width > 0 and item.height > 0]
        return items

    @staticmethod
    def _audit_row(row, min_width: int, min_height: int, min_product_similarity: float, view_classifier=None) -> OutputAuditItem:
        job_id, product_name, scene_id, model_breed, model_id, view, output_path_text, input_root_text, run_status = row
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
                reference_path = input_root / f"model_{view}.png"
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
            model_id=str(model_id),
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
        return PreflightIssue(code="COMFYUI_REMOVED", message="当前版本已移除 ComfyUI 出图入口，请使用 AI 生图。")

    def _attach_prompt_fragments(self, config: AppConfig, jobs) -> None:
        positive, negative = self._read_prompt_template(config.prompt_template_path)
        positive = self._append_prompt_fragment(positive, GLOBAL_REAL_PHOTO_PROMPT)
        negative = self._append_prompt_fragment(negative, GLOBAL_REAL_PHOTO_NEGATIVE_PROMPT)
        anchor_text = self._read_optional_text(config.anchor_rules_path)
        for job in jobs:
            job.locked_params["prompt_positive"] = positive
            job.locked_params["prompt_negative"] = negative
            job.locked_params["anchor_rules"] = self._extract_anchor_rules(anchor_text, job.view)

    @staticmethod
    def _append_prompt_fragment(base: str, fragment: str) -> str:
        base = base.strip()
        fragment = fragment.strip()
        if not fragment:
            return base
        if fragment in base:
            return base
        if not base:
            return fragment
        return f"{base}\n{fragment}"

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
            raise FileNotFoundError(f"工作流模板不存在，已停止生成，避免只出正面图: {workflow_template_path}")
        payload = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        views = payload.get("views")
        if not views:
            required_inputs = {str(item) for item in payload.get("required_inputs", [])}
            if {"model_front", "model_back", "model_side"}.issubset(required_inputs):
                views = ["front", "back", "side"]
            else:
                views = list((payload.get("view_map") or {}).keys()) or ["front"]
        return [str(view) for view in views if str(view).strip()] or ["front"]

    @staticmethod
    def _parse_output_size(output_size: str | None) -> tuple[int, int]:
        if not output_size:
            return OUTPUT_IMAGE_WIDTH, OUTPUT_IMAGE_HEIGHT
        match = re.fullmatch(r"\s*(\d+)\s*x\s*(\d+)\s*", str(output_size))
        if not match:
            return OUTPUT_IMAGE_WIDTH, OUTPUT_IMAGE_HEIGHT
        return int(match.group(1)), int(match.group(2))

    @staticmethod
    def _infer_aspect_ratio(width: int, height: int, aspect_ratio: str | None = None) -> str:
        value = str(aspect_ratio or "").strip()
        if value:
            return value
        if width == height:
            return "1:1"
        if width * 4 == height * 3:
            return "3:4"
        if width * 3 == height * 4:
            return "4:3"
        if width * 16 == height * 9:
            return "9:16"
        if width * 9 == height * 16:
            return "16:9"
        return f"{width}:{height}"

    @classmethod
    def _image_output_spec(cls, output_size: str | None = None, aspect_ratio: str | None = None) -> dict:
        width, height = cls._parse_output_size(output_size)
        ratio = cls._infer_aspect_ratio(width, height, aspect_ratio)
        orientation = "square" if width == height else "vertical" if height > width else "horizontal"
        size_text = f"{width}x{height}px"
        center_safe_composition = cls._center_safe_composition_rule(ratio, orientation)
        return {
            "width": width,
            "height": height,
            "aspect_ratio": ratio,
            "orientation": orientation,
            "size_text": size_text,
            "center_safe_composition": center_safe_composition,
            "composition_policy": (
                f"{ratio} {orientation} ecommerce image, {size_text}, dressed pet centered in the middle area, "
                "with natural in-scene breathing room on top, bottom, left and right, subject not filling the frame, "
                f"{center_safe_composition}, "
                "crop-friendly composition, JPG output format, no watermark, no AI-generated label, no added border or frame"
            ),
        }

    @staticmethod
    def _center_safe_composition_rule(ratio: str, orientation: str) -> str:
        base = (
            "visual center of the canvas; four-side breathing room; not standing from bottom edge to top edge"
        )
        ratio_rules = {
            "1:1": "subject height should stay around 58-68% of canvas height",
            "3:4": "subject height should stay around 62-72% of canvas height",
            "4:3": "subject width should stay around 48-58% of canvas width",
            "9:16": "subject height should stay around 58-68% of canvas height",
            "16:9": "subject width should stay around 42-52% of canvas width",
        }
        size_rule = ratio_rules.get(
            ratio,
            "subject should stay compact enough to leave clear margins on every side"
            if orientation in {"square", "vertical", "horizontal"}
            else "subject should stay compact enough to leave clear margins on every side",
        )
        return f"{base}; {size_rule}"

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
        load_rules = not self._is_manual_scene_selection(selection)
        for bundle in discover_product_inputs(batch_root):
            if should_stop is not None and should_stop():
                item_summaries.append(
                    ProductBatchItemSummary(product_name=bundle.product_name, input_root=bundle.input_root, error_message="STOP_REQUESTED")
                )
                continue
            try:
                if rules is None or shared_assets is None:
                    rules, shared_assets = self.preload(config, bundle.input_root, load_rules=load_rules)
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
            "model_front": input_root / "model_front.png",
            "model_back": input_root / "model_back.png",
            "model_side": input_root / "model_side.png",
        }
        required = ["model_front", "model_back", "model_side"]
        missing = [str(input_images[key]) for key in required if not input_images[key].exists()]
        if missing:
            raise FileNotFoundError(f"Missing required input images: {missing}")
        return AssetIndex(
            models_by_breed=assets.models_by_breed,
            scenes_by_name=assets.scenes_by_name,
            input_images=input_images,
        )
