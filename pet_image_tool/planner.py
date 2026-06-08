from __future__ import annotations

import uuid
from pathlib import Path

from .archive import ArchiveService
from .asset_registry import AssetRegistry
from .compliance import ComplianceValidator
from .models import AssetIndex, ProductRecord, RenderJob, RenderSelection, RuleSet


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
        category_rule = rules.category_rules.get(product.subcategory)
        if category_rule is None:
            raise ValueError(f"Rule missing for subcategory: {product.subcategory}")

        selection = selection or RenderSelection()
        scene_names = selection.scene_names or category_rule.scene_names
        selection_mode = "manual" if selection.model_breed or selection.scene_names else "default"
        views = views or ["front"]
        selected_model = (
            self._select_model(product, category_rule.preferred_breeds, rules, assets, selection.model_breed, allow_selected_fallback=False)
            if selection.model_breed
            else None
        )
        jobs: list[RenderJob] = []
        for index, rule_scene_name in enumerate(scene_names):
            scene_name = self._resolve_scene_name(
                rule_scene_name,
                assets,
                strict=bool(selection.scene_names) and not selection.allow_scene_aliases,
            )
            scene_asset = assets.scenes_by_name[scene_name]
            chosen_model = selected_model or self._select_model(
                product,
                category_rule.preferred_breeds,
                rules,
                assets,
                scene_asset.default_model_breed,
                allow_selected_fallback=True,
            )
            validation = self.validator.validate(
                product,
                rules,
                chosen_model.species,
                chosen_model.breed,
                scene_name.split("#", 1)[0] if selection.scene_names else rule_scene_name,
                validate_scene=not bool(selection.scene_names),
            )
            if not validation.passed:
                raise ValueError("; ".join(validation.reasons))
            for view in views:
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
                            "workflow_mode": "comfyui-template",
                            "selection_mode": selection_mode,
                            "style": product.style,
                            "scene": scene_name,
                            "rule_scene": rule_scene_name,
                            "rule_light": self._value_at(category_rule.light_profiles, index),
                            "rule_elements": self._value_at(category_rule.scene_elements, index),
                            "rule_visual_style": category_rule.visual_style,
                            "rule_focus": category_rule.focus,
                            "rule_constraints": category_rule.constraints,
                            "scene_background": str(scene_asset.background_image),
                            "model_reference": str(chosen_model.reference_image),
                            "model_view_reference": str(chosen_model.view_images.get(view, chosen_model.reference_image)),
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
                            suffix=f"{scene_name}-{view}",
                        ),
                    )
                )
        return jobs

    @staticmethod
    def _select_model(
        product: ProductRecord,
        preferred_breeds: list[str],
        rules: RuleSet,
        assets: AssetIndex,
        selected_breed: str = "",
        allow_selected_fallback: bool = True,
    ):
        normalized_selected_breed = AssetRegistry._normalize_breed(selected_breed) or selected_breed
        if selected_breed and allow_selected_fallback:
            candidate_breeds = [normalized_selected_breed, *(preferred_breeds or rules.dog_priority)]
        elif selected_breed:
            candidate_breeds = [normalized_selected_breed]
        else:
            candidate_breeds = preferred_breeds or rules.dog_priority
        for breed in candidate_breeds:
            models = assets.models_by_breed.get(breed)
            if models:
                return models[0]
        raise ValueError(f"No available model for product {product.product_id}")

    @staticmethod
    def _resolve_scene_name(rule_scene_name: str, assets: AssetIndex, strict: bool = False) -> str:
        if rule_scene_name in assets.scenes_by_name:
            return rule_scene_name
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
