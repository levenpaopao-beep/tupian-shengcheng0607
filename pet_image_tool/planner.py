from __future__ import annotations

import uuid
from pathlib import Path
import re
import json

from .archive import ArchiveService
from .asset_registry import AssetRegistry
from .compliance import ComplianceValidator
from .models import AssetIndex, ProductRecord, RenderJob, RenderSelection, RuleSet


WEB_UI_RESTART_HINT = "如果 Web UI 仍报旧错误，请双击项目根目录的“重启 Web UI.command”重启服务后再继续。"


class JobPlanner:
    def __init__(self) -> None:
        self.archive = ArchiveService()
        self.validator = ComplianceValidator()

    def plan(
        self,
        product: ProductRecord,
        rules: RuleSet,
        assets: AssetIndex,
        output_root: Path,
        selection: RenderSelection | None = None,
        views: list[str] | None = None,
    ) -> list[RenderJob]:
        selection = selection or RenderSelection()
        selected_model_keys = self._selected_model_keys(selection)
        selection_mode = "manual" if selected_model_keys or selection.scene_names else "default"
        manual_scene_mode = bool(selection.scene_names)
        category_rule = rules.category_rules.get(product.subcategory)
        if category_rule is None and not manual_scene_mode:
            raise ValueError(f"Rule missing for subcategory: {product.subcategory}. {WEB_UI_RESTART_HINT}")

        scene_names = selection.scene_names or category_rule.scene_names
        views = views or ["front"]
        preferred_breeds = category_rule.preferred_breeds if category_rule else []
        selected_models = [
            self._select_model(
                product,
                preferred_breeds,
                rules,
                assets,
                selected_key,
                allow_selected_fallback=not bool(selected_key),
            )
            for selected_key in (selected_model_keys or [""])
        ]
        jobs: list[RenderJob] = []
        for chosen_model in selected_models:
            for index, rule_scene_name in enumerate(scene_names):
                scene_name = self._resolve_scene_name(
                    rule_scene_name,
                    assets,
                    strict=bool(selection.scene_names) and not selection.allow_scene_aliases,
                )
                scene_asset = assets.scenes_by_name[scene_name]
                if not manual_scene_mode:
                    validation = self.validator.validate(
                        product,
                        rules,
                        chosen_model.species,
                        chosen_model.breed,
                        rule_scene_name,
                        validate_scene=True,
                    )
                    if not validation.passed:
                        raise ValueError("; ".join(validation.reasons))
                for view_index, view in enumerate(views, start=1):
                    model_view_reference, model_view_key, pose_anchor_warning, pose_anchor_warning_key = self._model_view_reference_info(
                        chosen_model,
                        view,
                    )
                    jobs.append(
                        RenderJob(
                            job_id=str(uuid.uuid4()),
                            product_id=product.product_id,
                            product_name=product.product_name,
                            category=product.category,
                            subcategory=product.subcategory,
                            scene_id=scene_name,
                            model_id=chosen_model.model_id,
                            model_species=chosen_model.species,
                            model_breed=chosen_model.breed,
                            view=view,
                            input_images=assets.input_images,
                            locked_params={
                                "workflow_mode": "doubao-primary",
                                "selection_mode": selection_mode,
                                "style": product.style,
                                "scene": scene_name,
                                "rule_scene": rule_scene_name,
                                "rule_light": self._value_at(category_rule.light_profiles, index) if category_rule else "",
                                "rule_elements": self._value_at(category_rule.scene_elements, index) if category_rule else scene_asset.note,
                                "rule_visual_style": category_rule.visual_style if category_rule else product.style,
                                "rule_focus": category_rule.focus if category_rule else product.subcategory,
                                "rule_constraints": category_rule.constraints if category_rule else "",
                                "scene_background": str(scene_asset.background_image),
                                "model_reference": str(chosen_model.reference_image),
                                "model_view_reference": str(model_view_reference),
                                "model_view_reference_key": model_view_key,
                                "model_side_reference": str(
                                    chosen_model.view_images.get("sitting_side")
                                    or chosen_model.view_images.get("side")
                                    or chosen_model.view_images.get("standing_side")
                                    or ""
                                ),
                                "model_pose_anchor_warning": pose_anchor_warning,
                                "model_pose_anchor_warning_key": pose_anchor_warning_key,
                                "model_identity_references": json.dumps(
                                    [str(path) for path in self._model_identity_reference_images(chosen_model.root, chosen_model.reference_image)],
                                    ensure_ascii=False,
                                ),
                                "model_label": chosen_model.label or chosen_model.model_id,
                                "model_prompt": chosen_model.prompt,
                                "model_style_constraints": chosen_model.style_constraints,
                                "model_positive_prompt": chosen_model.positive_prompt or chosen_model.prompt,
                                "model_negative_prompt": chosen_model.negative_prompt,
                                "scene_prompt": scene_asset.prompt,
                                "scene_style_constraints": scene_asset.style_constraints,
                                "scene_positive_prompt": scene_asset.positive_prompt or scene_asset.prompt,
                                "scene_negative_prompt": scene_asset.negative_prompt,
                                "scene_category": scene_asset.category,
                                "scene_note": scene_asset.note,
                                "scene_default_model": scene_asset.default_model_breed,
                            },
                            output_path=self.archive.build_output_path(
                                output_root,
                                product.product_name,
                                chosen_model.label or chosen_model.model_id,
                                suffix=scene_name,
                                sequence_number=view_index,
                            ),
                        )
                    )
        return jobs

    @staticmethod
    def _selected_model_keys(selection: RenderSelection) -> list[str]:
        keys = [key.strip() for key in selection.model_breeds if key.strip()]
        legacy_key = selection.model_breed.strip()
        if legacy_key and legacy_key not in keys:
            keys.insert(0, legacy_key)
        return keys

    @staticmethod
    def _model_view_reference(model, view: str) -> Path:
        return JobPlanner._model_view_reference_info(model, view)[0]

    @staticmethod
    def _model_view_reference_info(model, view: str) -> tuple[Path, str, str, str]:
        view_preferences = {
            "front": ["sitting_front", "front", "standing_front"],
            "side": ["sitting_side", "side", "standing_side"],
            "back": ["sitting_back", "back"],
        }
        selected_key = "reference_image"
        selected_path = model.reference_image
        for key in view_preferences.get(view, [view]):
            path = model.view_images.get(key)
            if path and path.exists():
                selected_key = key
                selected_path = path
                break
        preferred_pose_key = {
            "front": "sitting_front",
            "side": "sitting_side",
            "back": "sitting_back",
        }.get(view, "")
        pose_anchor_warning = ""
        if preferred_pose_key:
            preferred_path = model.view_images.get(preferred_pose_key)
            if not (preferred_path and preferred_path.exists()) and selected_key in {"front", "side", "back"}:
                pose_anchor_warning = (
                    f"Model pose anchor warning: selected model library lacks {preferred_pose_key}; "
                    f"fixed_model_view uses the closest available target-model view {selected_key} as pet body and composition authority. "
                    "Never copy the source pet body proportions, scale or camera distance from the worn garment reference."
                )
        return selected_path, selected_key, pose_anchor_warning, preferred_pose_key if pose_anchor_warning else ""

    @staticmethod
    def _model_identity_reference_images(model_root: Path, primary_reference: Path, limit: int = 8) -> list[Path]:
        suffixes = {".png", ".jpg", ".jpeg", ".webp"}
        images = [path for path in sorted(model_root.iterdir()) if path.is_file() and path.suffix.lower() in suffixes]
        ordered: list[Path] = []
        for path in [primary_reference, *images]:
            if path.exists() and path not in ordered:
                ordered.append(path)
            if len(ordered) >= limit:
                break
        return ordered

    @staticmethod
    def _select_model(
        product: ProductRecord,
        preferred_breeds: list[str],
        rules: RuleSet,
        assets: AssetIndex,
        selected_breed: str = "",
        allow_selected_fallback: bool = True,
    ):
        if selected_breed:
            selected_model = JobPlanner._find_model_by_selection_key(assets, selected_breed)
            if selected_model:
                if not (selected_model.root / "manifest.json").exists():
                    raise ValueError(
                        f"手动选择的模特“{selected_model.label or selected_model.model_id}”还不是专属五视图模特。"
                        "请到“管理模特”用站立正/站立侧/坐姿正/坐姿侧/坐姿背上传一次，升级后再出图。"
                    )
                return selected_model
        normalized_selected_breed = AssetRegistry._normalize_breed(selected_breed) or selected_breed
        if selected_breed and allow_selected_fallback:
            candidate_breeds = [normalized_selected_breed, *(preferred_breeds or rules.dog_priority)]
        elif selected_breed:
            candidate_breeds = [normalized_selected_breed]
        else:
            candidate_breeds = preferred_breeds or rules.dog_priority
        if not candidate_breeds:
            for breed in sorted(assets.models_by_breed):
                models = assets.models_by_breed.get(breed)
                if models:
                    return models[0]
        for breed in candidate_breeds:
            models = assets.models_by_breed.get(breed)
            if models:
                return models[0]
        raise ValueError(f"No available model for product {product.product_id}")

    @staticmethod
    def _find_model_by_selection_key(assets: AssetIndex, selected_key: str):
        selected = selected_key.strip()
        if not selected:
            return None
        for models in assets.models_by_breed.values():
            for model in models:
                if selected in {model.model_id, model.label, model.root.name, model.breed}:
                    return model
        return None

    @staticmethod
    def _resolve_scene_name(rule_scene_name: str, assets: AssetIndex, strict: bool = False) -> str:
        if rule_scene_name in assets.scenes_by_name:
            return rule_scene_name
        variant_match = re.fullmatch(r"(.+)-(\d+)", rule_scene_name)
        if variant_match:
            variant_scene_name = f"{variant_match.group(1)}#{variant_match.group(2)}"
            if variant_scene_name in assets.scenes_by_name:
                return variant_scene_name
        if strict:
            raise ValueError(f"Manual scene asset missing: {rule_scene_name}")
        scene_aliases = {
            "秋日街头": ["户外街景"],
            "室内衣帽间": ["影棚纯色", "室内卧室"],
            "卧室": ["卧室软垫区", "暖光卧室", "阳光落地窗房间"],
            "卧室景": ["暖光卧室", "卧室软垫区", "阳光落地窗房间"],
            "阳台绿植": ["影棚纯色"],
            "沙滩度假": ["户外街景"],
        }
        for candidate in scene_aliases.get(rule_scene_name, []):
            if candidate in assets.scenes_by_name:
                return candidate
        if rule_scene_name and "#" not in rule_scene_name:
            normalized_scene_name = rule_scene_name.replace("-", "#")
            if normalized_scene_name in assets.scenes_by_name:
                return normalized_scene_name
        available = sorted(assets.scenes_by_name)
        if not available:
            raise ValueError(f"No scene assets available for {rule_scene_name}")
        return available[0]

    @staticmethod
    def _value_at(values: list[str], index: int) -> str:
        if not values:
            return ""
        if index < len(values):
            return values[index]
        return values[-1]
