from __future__ import annotations

import json
from pathlib import Path
import re

from .models import AssetIndex, ModelAsset, SceneAsset
from .model_presets import (
    MODEL_REAL_PHOTO_NEGATIVE_PROMPT,
    MODEL_REAL_PHOTO_PROMPT,
    MODEL_REAL_PHOTO_STYLE_CONSTRAINTS,
)


class AssetRegistry:
    def build_index(self, model_root: Path, scene_root: Path, input_root: Path) -> AssetIndex:
        model_prompts = self._load_prompt_library(model_root / "模特风格解析库.json", "models")
        models_by_breed: dict[str, list[ModelAsset]] = {}
        for asset in self.scan_models(model_root, model_prompts):
            models_by_breed.setdefault(asset.breed, []).append(asset)

        scene_prompts = self._load_prompt_library(scene_root / "场景风格解析库.json", "scenes")
        scenes_by_name = {asset.scene_id: asset for asset in self.scan_scenes(scene_root, scene_prompts)}

        input_images = {
            "model_front": input_root / "model_front.png",
            "model_back": input_root / "model_back.png",
            "model_side": input_root / "model_side.png",
        }
        required = ["model_front", "model_back", "model_side"]
        missing = [str(input_images[key]) for key in required if not input_images[key].exists()]
        if missing:
            raise FileNotFoundError(f"Missing required input images: {missing}")

        return AssetIndex(models_by_breed=models_by_breed, scenes_by_name=scenes_by_name, input_images=input_images)

    def scan_models(self, model_root: Path, prompt_payloads: dict[str, dict] | None = None) -> list[ModelAsset]:
        prompt_payloads = prompt_payloads or {}
        if not model_root.exists():
            return []
        assets: list[ModelAsset] = []
        manifests = list(model_root.glob("*/*/*/manifest.json"))
        for manifest in manifests:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            if not payload.get("enabled", True):
                continue
            prompt_payload = prompt_payloads.get(payload["model_id"], {})
            prompt = self._with_model_realism_prompt(str(payload.get("positive_prompt") or prompt_payload.get("positive_prompt", "")))
            negative_prompt = self._with_model_realism_negative(str(payload.get("negative_prompt") or prompt_payload.get("negative_prompt", "")))
            style_constraints = self._with_model_realism_style(str(payload.get("note") or prompt_payload.get("style_constraints", "")))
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
                    style_constraints=style_constraints,
                    positive_prompt=prompt,
                    negative_prompt=negative_prompt,
                    enabled=True,
                )
            )

        for image_path in self._iter_images(model_root):
            if image_path.parent != model_root:
                continue
            breed = self._normalize_breed(image_path.parent.name if image_path.parent != model_root else image_path.stem)
            if not breed:
                continue
            prompt_payload = prompt_payloads.get(image_path.stem, {})
            prompt = self._with_model_realism_prompt(str(prompt_payload.get("positive_prompt", "")))
            style_constraints = self._with_model_realism_style(str(prompt_payload.get("style_constraints", "")))
            assets.append(
                ModelAsset(
                    model_id=image_path.stem,
                    species=self._infer_species(breed),
                    breed=breed,
                    label=image_path.stem,
                    root=image_path.parent,
                    reference_image=image_path,
                    prompt=prompt,
                    style_constraints=style_constraints,
                    positive_prompt=prompt,
                    negative_prompt=self._with_model_realism_negative(str(prompt_payload.get("negative_prompt", ""))),
                )
            )
        for child in sorted([path for path in model_root.iterdir() if path.is_dir()], key=lambda item: item.name):
            if child.name in {"dog", "cat", "_deleted_assets"}:
                continue
            images = [path for path in self._iter_images(child) if path.parent == child]
            if not images:
                continue
            breed = self._normalize_breed(child.name)
            if not breed:
                continue
            reference_image = self._legacy_model_front_override(child, images) or self._select_legacy_reference_image(images)
            prompt_payload = self._prompt_payload_for(prompt_payloads, child.name, reference_image.stem)
            prompt = self._with_model_realism_prompt(str(prompt_payload.get("positive_prompt", "")))
            style_constraints = self._with_model_realism_style(str(prompt_payload.get("style_constraints", "")))
            assets.append(
                ModelAsset(
                    model_id=child.name,
                    species=self._infer_species(breed),
                    breed=breed,
                    label=self._display_model_label(child.name),
                    root=child,
                    reference_image=reference_image,
                    thumbnail_image=reference_image,
                    view_images={
                        key: value
                        for key, value in {
                            "front": reference_image,
                            "back": self._model_view_image(images, ("背面", "back"), ("侧面", "侧背", "side", "front", "正面")),
                            "side": self._model_view_image(images, ("侧面", "侧背", "side"), ("背面", "back", "front", "正面")),
                        }.items()
                        if value is not None
                    },
                    prompt=prompt,
                    style_constraints=style_constraints,
                    positive_prompt=prompt,
                    negative_prompt=self._with_model_realism_negative(str(prompt_payload.get("negative_prompt", ""))),
                )
            )
        return assets

    @staticmethod
    def _append_text(base: str, fragment: str) -> str:
        base = base.strip()
        fragment = fragment.strip()
        if not fragment:
            return base
        if fragment in base:
            return base
        if not base:
            return fragment
        return f"{base}；{fragment}"

    @classmethod
    def _with_model_realism_prompt(cls, prompt: str) -> str:
        return cls._append_text(prompt, MODEL_REAL_PHOTO_PROMPT)

    @classmethod
    def _with_model_realism_style(cls, style_constraints: str) -> str:
        return cls._append_text(style_constraints, MODEL_REAL_PHOTO_STYLE_CONSTRAINTS)

    @classmethod
    def _with_model_realism_negative(cls, negative_prompt: str) -> str:
        return cls._append_text(negative_prompt, MODEL_REAL_PHOTO_NEGATIVE_PROMPT)

    def scan_scenes(self, scene_root: Path, prompt_payloads: dict[str, dict] | None = None) -> list[SceneAsset]:
        prompt_payloads = prompt_payloads or {}
        if not scene_root.exists():
            return []
        assets: list[SceneAsset] = []
        scene_manifests = list(scene_root.glob("*/manifest.json"))
        manifest_scene_ids: set[str] = set()
        manifest_roots: set[Path] = set()
        if scene_manifests:
            for manifest in scene_manifests:
                if "_deleted_assets" in manifest.relative_to(scene_root).parts:
                    continue
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                if not payload.get("enabled", True):
                    continue
                manifest_scene_ids.add(str(payload["scene_id"]))
                manifest_roots.add(manifest.parent)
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

        for image_path in self._iter_images(scene_root):
            if "_deleted_assets" in image_path.relative_to(scene_root).parts:
                continue
            if any(image_path.is_relative_to(root) for root in manifest_roots):
                continue
            scene_name = image_path.stem
            if scene_name in manifest_scene_ids:
                continue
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
            "泰迪": "泰迪",
            "吉娃娃": "吉娃娃",
            "比熊": "比熊",
            "法斗": "法斗",
            "德文卷毛猫": "德文猫",
            "德文猫": "德文猫",
            "雪纳瑞": "雪纳瑞",
            "唯美的雪纳瑞": "雪纳瑞",
            "约克夏": "约克夏",
            "西施犬": "西施犬",
            "马尔济斯": "马尔济斯",
        }
        for key, value in mapping.items():
            if key in name:
                return value
        match = re.search(r"(腊肠|贵宾|泰迪|吉娃娃|比熊|法斗|德文猫|雪纳瑞|约克夏|西施犬|西高地|马尔济斯)", name)
        return match.group(1) if match else ""

    @staticmethod
    def _display_model_label(name: str) -> str:
        aliases = {
            "唯美的雪纳瑞": "唯美雪纳瑞",
        }
        return aliases.get(name, name)

    @staticmethod
    def _legacy_model_front_override(root: Path, images: list[Path]) -> Path | None:
        front_hints = {
            "唯美的雪纳瑞": ("08_47_07",),
        }
        for token in front_hints.get(root.name, ()):
            for image in images:
                if token in image.stem:
                    return image
        return None

    @staticmethod
    def _select_legacy_reference_image(images: list[Path]) -> Path:
        front_tokens = ("正面", "front", "自然表情", "展示图")
        back_tokens = ("背面", "侧面", "侧背", "back", "side")
        for image in images:
            name = image.name.lower()
            if any(token.lower() in name for token in front_tokens) and not any(token.lower() in name for token in back_tokens):
                return image
        non_back_candidates = [
            image
            for image in images
            if not any(token.lower() in image.name.lower() for token in back_tokens)
        ]
        return (non_back_candidates or images)[0]

    @staticmethod
    def _model_view_image(images: list[Path], include_tokens: tuple[str, ...], exclude_tokens: tuple[str, ...] = ()) -> Path | None:
        for image in images:
            name = image.name.lower()
            if any(token.lower() in name for token in include_tokens) and not any(token.lower() in name for token in exclude_tokens):
                return image
        for image in images:
            name = image.name.lower()
            if any(token.lower() in name for token in include_tokens):
                return image
        return None

    @staticmethod
    def _prompt_payload_for(prompt_payloads: dict[str, dict], *keys: str) -> dict:
        for key in keys:
            if key in prompt_payloads:
                return prompt_payloads[key]
        return {}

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
