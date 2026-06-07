from __future__ import annotations

import json
from pathlib import Path
import re

from .models import AssetIndex, ModelAsset, SceneAsset


class AssetRegistry:
    def build_index(self, model_root: Path, scene_root: Path, input_root: Path) -> AssetIndex:
        models_by_breed: dict[str, list[ModelAsset]] = {}
        manifests = list(model_root.glob("*/*/*/manifest.json"))
        if manifests:
            for manifest in manifests:
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                asset = ModelAsset(
                    model_id=payload["model_id"],
                    species=payload["species"],
                    breed=payload["breed"],
                    label=payload["label"],
                    root=manifest.parent,
                    reference_image=manifest.parent / "reference.png",
                )
                models_by_breed.setdefault(asset.breed, []).append(asset)
        else:
            for image_path in self._iter_images(model_root):
                breed = self._normalize_breed(image_path.parent.name if image_path.parent != model_root else image_path.stem)
                if not breed:
                    continue
                asset = ModelAsset(
                    model_id=image_path.stem,
                    species=self._infer_species(breed),
                    breed=breed,
                    label=image_path.stem,
                    root=image_path.parent,
                    reference_image=image_path,
                )
                models_by_breed.setdefault(asset.breed, []).append(asset)

        scenes_by_name: dict[str, SceneAsset] = {}
        scene_manifests = list(scene_root.glob("*/manifest.json"))
        if scene_manifests:
            for manifest in scene_manifests:
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                asset = SceneAsset(
                    scene_id=payload["scene_id"],
                    label=payload["label"],
                    root=manifest.parent,
                    background_image=manifest.parent / "background.png",
                )
                scenes_by_name[asset.scene_id] = asset
        else:
            for image_path in self._iter_images(scene_root):
                scene_name = image_path.stem
                scenes_by_name[scene_name] = SceneAsset(
                    scene_id=scene_name,
                    label=scene_name,
                    root=image_path.parent,
                    background_image=image_path,
                )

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
