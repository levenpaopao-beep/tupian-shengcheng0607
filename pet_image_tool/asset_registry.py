from __future__ import annotations

import json
from pathlib import Path
import re

from .models import AssetIndex, ModelAsset, SceneAsset


class AssetRegistry:
    def build_index(self, model_root: Path, scene_root: Path, input_root: Path) -> AssetIndex:
        model_prompts = self._load_prompt_library(model_root / "模特风格解析库.json", "models")
        models_by_breed: dict[str, list[ModelAsset]] = {}
        for asset in self.scan_models(model_root, model_prompts):
            models_by_breed.setdefault(asset.breed, []).append(asset)

        scene_prompts = self._load_prompt_library(scene_root / "场景风格解析库.json", "scenes")
        scenes_by_name = {asset.scene_id: asset for asset in self.scan_scenes(scene_root, scene_prompts)}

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

        return AssetIndex(models_by_breed=models_by_breed, scenes_by_name=scenes_by_name, input_images=input_images)

    def scan_models(self, model_root: Path, prompt_payloads: dict[str, dict] | None = None) -> list[ModelAsset]:
        prompt_payloads = prompt_payloads or {}
        assets: list[ModelAsset] = []
        manifests = list(model_root.glob("*/*/*/manifest.json"))
        if manifests:
            for manifest in manifests:
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                if not payload.get("enabled", True):
                    continue
                prompt_payload = prompt_payloads.get(payload["model_id"], {})
                prompt = str(payload.get("positive_prompt") or prompt_payload.get("positive_prompt", ""))
                negative_prompt = str(payload.get("negative_prompt", ""))
                view_images = {
                    str(view): manifest.parent / str(filename)
                    for view, filename in (payload.get("view_images") or {}).items()
                    if filename
                }
                assets.append(
                    ModelAsset(
                        model_id=payload["model_id"],
                        species=payload["species"],
                        breed=payload["breed"],
                        label=payload["label"],
                        root=manifest.parent,
                        reference_image=manifest.parent / str(payload.get("reference_image", "reference.png")),
                        thumbnail_image=manifest.parent / str(payload.get("thumbnail_image", "thumbnail.png")),
                        view_images=view_images,
                        prompt=prompt,
                        style_constraints=str(prompt_payload.get("style_constraints", "")),
                        positive_prompt=prompt,
                        negative_prompt=negative_prompt,
                        enabled=True,
                    )
                )
            return assets

        for image_path in self._iter_images(model_root):
            breed = self._normalize_breed(image_path.parent.name if image_path.parent != model_root else image_path.stem)
            if not breed:
                continue
            prompt_payload = prompt_payloads.get(image_path.stem, {})
            assets.append(
                ModelAsset(
                    model_id=image_path.stem,
                    species=self._infer_species(breed),
                    breed=breed,
                    label=image_path.stem,
                    root=image_path.parent,
                    reference_image=image_path,
                    prompt=str(prompt_payload.get("positive_prompt", "")),
                    style_constraints=str(prompt_payload.get("style_constraints", "")),
                )
            )
        return assets

    def scan_scenes(self, scene_root: Path, prompt_payloads: dict[str, dict] | None = None) -> list[SceneAsset]:
        prompt_payloads = prompt_payloads or {}
        assets: list[SceneAsset] = []
        scene_manifests = list(scene_root.glob("*/manifest.json"))
        if scene_manifests:
            for manifest in scene_manifests:
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                if not payload.get("enabled", True):
                    continue
                prompt_payload = prompt_payloads.get(payload["scene_id"], {})
                variant_names = payload.get("variants") or [payload.get("background_image", "background.png")]
                variants = [manifest.parent / str(name) for name in variant_names if name]
                background_name = payload.get("background_image") or (Path(variant_names[0]).name if variant_names else "background.png")
                prompt = str(payload.get("positive_prompt") or prompt_payload.get("positive_prompt", ""))
                style_constraints = str(payload.get("note") or prompt_payload.get("style_constraints", ""))
                asset = SceneAsset(
                    scene_id=payload["scene_id"],
                    label=payload["label"],
                    root=manifest.parent,
                    background_image=manifest.parent / str(background_name),
                    prompt=prompt,
                    style_constraints=style_constraints,
                    category=str(payload.get("category", "")),
                    note=str(payload.get("note", "")),
                    positive_prompt=prompt,
                    negative_prompt=str(payload.get("negative_prompt", "")),
                    default_model_breed=str(payload.get("default_model_breed", "")),
                    enabled=True,
                    variants=variants,
                )
                assets.append(asset)
                for index, variant in enumerate(variants[1:], start=2):
                    assets.append(
                        SceneAsset(
                            scene_id=f"{asset.scene_id}#{index}",
                            label=f"{asset.scene_id}（变体{index}）",
                            root=manifest.parent,
                            background_image=variant,
                            prompt=asset.prompt,
                            style_constraints=asset.style_constraints,
                            category=asset.category,
                            note=asset.note,
                            positive_prompt=asset.positive_prompt,
                            negative_prompt=asset.negative_prompt,
                            default_model_breed=asset.default_model_breed,
                            enabled=True,
                            variants=variants,
                        )
                    )
            return assets

        for image_path in self._iter_images(scene_root):
            scene_name = image_path.stem
            prompt_payload = prompt_payloads.get(scene_name, {})
            assets.append(
                SceneAsset(
                    scene_id=scene_name,
                    label=scene_name,
                    root=image_path.parent,
                    background_image=image_path,
                    prompt=str(prompt_payload.get("positive_prompt", "")),
                    style_constraints=str(prompt_payload.get("style_constraints", "")),
                )
            )
        return assets

    @staticmethod
    def _iter_images(root: Path):
        for pattern in ("*.png", "*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.webp"):
            yield from root.rglob(pattern)

    @staticmethod
    def _normalize_breed(name: str) -> str:
        mapping = {
            "腊肠犬": "腊肠",
            "贵宾": "贵宾",
            "泰迪": "贵宾",
            "吉娃娃": "吉娃娃",
            "比熊": "比熊",
            "法斗": "法斗",
            "德文卷毛猫": "德文猫",
            "德文猫": "德文猫",
            "雪纳瑞": "雪纳瑞",
            "唯美的雪纳瑞": "雪纳瑞",
            "约克夏": "约克夏",
            "西施犬": "西高地",
            "马尔济斯": "马尔济斯",
        }
        for key, value in mapping.items():
            if key in name:
                return value
        match = re.search(r"(腊肠|贵宾|吉娃娃|比熊|法斗|德文猫|雪纳瑞|约克夏|西高地|马尔济斯)", name)
        return match.group(1) if match else ""

    @staticmethod
    def _infer_species(breed: str) -> str:
        return "cat" if breed in {"德文猫", "无毛猫"} else "dog"

    @staticmethod
    def _load_prompt_library(path: Path, top_key: str) -> dict[str, dict]:
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        entries = payload.get(top_key, payload)
        if isinstance(entries, list):
            result = {}
            for item in entries:
                if isinstance(item, dict):
                    key = item.get("model_id") or item.get("scene_id") or item.get("id") or item.get("name")
                    if key:
                        result[str(key)] = item
            return result
        if isinstance(entries, dict):
            return {str(key): value for key, value in entries.items() if isinstance(value, dict)}
        return {}
