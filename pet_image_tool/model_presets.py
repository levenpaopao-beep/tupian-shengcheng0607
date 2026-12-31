from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from PIL import Image

from .scene_presets import IMAGE_SUFFIXES


@dataclass(slots=True)
class ModelPreset:
    model_id: str
    species: str
    breed: str
    label: str
    root: Path
    reference_image: Path
    thumbnail_image: Path
    positive_prompt: str
    negative_prompt: str
    view_images: dict[str, Path] | None = None
    note: str = ""
    enabled: bool = True


MODEL_POSE_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("standing_front", "站立正面", "standing_front.png"),
    ("standing_side", "站立侧面", "standing_side.png"),
    ("sitting_front", "坐姿正面", "sitting_front.png"),
    ("sitting_side", "坐姿侧面", "sitting_side.png"),
    ("sitting_back", "坐姿背面", "sitting_back.png"),
)

MODEL_REAL_PHOTO_PROMPT = (
    "统一真实实拍要求：接近真实实物拍摄感，不要卡通风格，不要塑料风格，不要油画感，不要漫画感；"
    "宠物必须有真实宠物毛发，毛发柔和哑光、有自然毛束、细碎飞毛、轻微不均匀纹理和品种对应的真实修剪质感；"
    "后续生成的姿势、体型和画面比例必须跟随当前同视角目标模特锚点；穿着参考图只负责衣服"
)

MODEL_REAL_PHOTO_STYLE_CONSTRAINTS = (
    "保持真实宠物毛发、真实拍摄光影和自然体型比例；禁止把宠物做成玩偶、塑料模型、CG、油画、漫画或过度磨皮的假毛发质感"
)

MODEL_REAL_PHOTO_NEGATIVE_PROMPT = (
    "cartoon, illustration, anime, comic, oil painting, painterly, plastic pet, plush toy, CG dog, doll-like pet, waxy fur, "
    "fake fur, glowing fur, metallic fur shine, over-smoothed AI pet, synthetic repeated curls, unrealistic pet hair"
)


class ModelPresetStore:
    def save(
        self,
        model_root: Path,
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
        positive_prompt: str = "",
        negative_prompt: str = "",
        enabled: bool = True,
        overwrite: bool = False,
    ) -> ModelPreset:
        clean_name = _clean_model_name(model_name)
        clean_species = species.strip() or _infer_species(breed)
        clean_breed = breed.strip()
        if not clean_name:
            raise ValueError("Model name is required")
        if clean_species not in {"dog", "cat"}:
            raise ValueError("Model species must be dog or cat")
        if not clean_breed:
            raise ValueError("Model breed is required")
        pose_sources = {
            "standing_front": standing_front_image,
            "standing_side": standing_side_image,
            "sitting_front": sitting_front_image,
            "sitting_side": sitting_side_image,
            "sitting_back": sitting_back_image,
        }
        pose_mode = any(path is not None for path in pose_sources.values())
        if pose_mode and standing_front_image is None:
            standing_front_image = reference_image
            pose_sources["standing_front"] = reference_image
        for image_path in [reference_image, back_image, side_image, *pose_sources.values()]:
            if image_path is not None:
                self._validate_image(image_path)

        model_dir = model_root / clean_species / clean_breed / clean_name
        manifest_path = model_dir / "manifest.json"
        if manifest_path.exists() and not overwrite:
            raise ValueError(f"Model already exists: {clean_name}")

        model_dir.mkdir(parents=True, exist_ok=True)
        view_images: dict[str, str] = {}
        if pose_mode:
            pose_targets: dict[str, str] = {}
            for key, _label, filename in MODEL_POSE_VIEWS:
                source = pose_sources.get(key)
                if source is None:
                    continue
                target = model_dir / filename
                if source.resolve() != target.resolve():
                    with Image.open(source) as image:
                        image.convert("RGB").save(target)
                pose_targets[key] = target.name
                view_images[key] = target.name
            if "standing_front" in pose_targets:
                view_images["front"] = pose_targets["standing_front"]
            elif "sitting_front" in pose_targets:
                view_images["front"] = pose_targets["sitting_front"]
            if "standing_side" in pose_targets:
                view_images["side"] = pose_targets["standing_side"]
            elif "sitting_side" in pose_targets:
                view_images["side"] = pose_targets["sitting_side"]
            if "sitting_back" in pose_targets:
                view_images["back"] = pose_targets["sitting_back"]
            target_reference = model_dir / view_images.get("front", next(iter(pose_targets.values())))
        else:
            target_reference = model_dir / "reference.png"
            if reference_image.resolve() != target_reference.resolve():
                with Image.open(reference_image) as image:
                    image.convert("RGB").save(target_reference)
            view_images = {"front": target_reference.name}
            if back_image is not None:
                target_back = model_dir / "back.png"
                if back_image.resolve() != target_back.resolve():
                    with Image.open(back_image) as image:
                        image.convert("RGB").save(target_back)
                view_images["back"] = target_back.name
            if side_image is not None:
                target_side = model_dir / "side.png"
                if side_image.resolve() != target_side.resolve():
                    with Image.open(side_image) as image:
                        image.convert("RGB").save(target_side)
                view_images["side"] = target_side.name
        thumbnail = model_dir / "thumbnail.png"
        _write_thumbnail(target_reference, thumbnail)

        model_prompt = positive_prompt.strip() or build_model_positive_prompt(
            clean_name,
            clean_species,
            clean_breed,
            note,
            view_images=view_images,
        )
        model_negative = negative_prompt.strip() or build_model_negative_prompt(clean_name)
        payload = {
            "model_id": clean_name,
            "species": clean_species,
            "breed": clean_breed,
            "label": clean_name,
            "note": note,
            "positive_prompt": model_prompt,
            "negative_prompt": model_negative,
            "enabled": enabled,
            "reference_image": target_reference.name,
            "thumbnail_image": "thumbnail.png",
            "view_images": view_images,
        }
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return ModelPreset(
            model_id=clean_name,
            species=clean_species,
            breed=clean_breed,
            label=clean_name,
            root=model_dir,
            reference_image=target_reference,
            thumbnail_image=thumbnail,
            positive_prompt=model_prompt,
            negative_prompt=model_negative,
            view_images={key: model_dir / filename for key, filename in view_images.items()},
            note=note,
            enabled=enabled,
        )

    def load_all(self, model_root: Path, include_disabled: bool = False) -> list[ModelPreset]:
        presets: list[ModelPreset] = []
        for manifest in sorted(model_root.glob("*/*/*/manifest.json")):
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            enabled = bool(payload.get("enabled", True))
            if not enabled and not include_disabled:
                continue
            presets.append(
                ModelPreset(
                    model_id=str(payload["model_id"]),
                    species=str(payload["species"]),
                    breed=str(payload["breed"]),
                    label=str(payload.get("label", payload["model_id"])),
                    root=manifest.parent,
                    reference_image=manifest.parent / str(payload.get("reference_image", "reference.png")),
                    thumbnail_image=manifest.parent / str(payload.get("thumbnail_image", "thumbnail.png")),
                    positive_prompt=str(payload.get("positive_prompt", "")),
                    negative_prompt=str(payload.get("negative_prompt", "")),
                    view_images={
                        str(view): manifest.parent / str(filename)
                        for view, filename in (payload.get("view_images") or {}).items()
                        if filename
                    },
                    note=str(payload.get("note", "")),
                    enabled=enabled,
                )
            )
        return presets

    def delete(self, model_root: Path, model_name: str) -> bool:
        clean_name = _clean_model_name(model_name)
        for manifest in model_root.glob("*/*/*/manifest.json"):
            if manifest.parent.name == clean_name:
                _move_to_deleted(model_root, manifest.parent)
                return True
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            if payload.get("model_id") == clean_name:
                _move_to_deleted(model_root, manifest.parent)
                return True
        legacy_dir = model_root / clean_name
        if legacy_dir.is_dir() and legacy_dir.name not in {"dog", "cat", "_deleted_assets"}:
            _move_to_deleted(model_root, legacy_dir)
            return True
        return False

    @staticmethod
    def _validate_image(image_path: Path) -> None:
        if image_path.suffix not in IMAGE_SUFFIXES:
            raise ValueError(f"Unsupported model image format: {image_path}")
        try:
            with Image.open(image_path) as image:
                image.verify()
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Invalid model image: {image_path}") from exc


def build_model_positive_prompt(
    model_name: str,
    species: str,
    breed: str,
    note: str = "",
    view_images: dict[str, str] | None = None,
) -> str:
    species_label = "猫咪" if species == "cat" else "狗狗"
    identity = f"{model_name}，固定{species_label}模特，品种：{breed}"
    consistency = "保持五官、毛色、体型、毛发纹理和参考形象一致，不随机改变身份特征"
    pose_prompt = _model_pose_prompt(view_images or {})
    return "，".join(part for part in [identity, note.strip(), pose_prompt, consistency, _model_real_photo_prompt(species)] if part)


def _model_real_photo_prompt(species: str) -> str:
    if species == "cat":
        return MODEL_REAL_PHOTO_PROMPT.replace("真狗穿着参考图", "真猫穿着参考图")
    return MODEL_REAL_PHOTO_PROMPT


def _model_pose_prompt(view_images: dict[str, str]) -> str:
    available = [label for key, label, _filename in MODEL_POSE_VIEWS if view_images.get(key)]
    if not available:
        return ""
    return (
        "专属模特锚点已提供："
        + "、".join(available)
        + MODEL_POSE_ANCHOR_SENTENCE
    )


# 旧版锚点句把“站坐姿态”也交给模特图，和“姿势跟随同视角穿着原图”冲突（2026-12-31 修正）。
LEGACY_MODEL_POSE_ANCHOR_SENTENCE = "；后续生成必须以这些原始模特图锚定同一只宠物的脸型、耳朵、毛色、体型、身长、腿长、毛发质感和站坐姿态，缺失视角按最接近的已提供锚点自然补足"
MODEL_POSE_ANCHOR_SENTENCE = (
    "；后续生成必须以这些原始模特图锚定同一只宠物的脸型、耳朵、毛色、体型、身长、腿长和毛发质感，缺失视角按最接近的已提供锚点自然补足；"
    "锚点图里的站姿或坐姿只用于看清身体比例，实际姿势、朝向和拍摄角度一律跟随同视角穿着原图"
)


def normalize_model_pose_prompt(text: str) -> str:
    """把已入库模特 Prompt 中的旧版锚点句替换为新版，无需改写各模特 manifest。"""
    return (text or "").replace(LEGACY_MODEL_POSE_ANCHOR_SENTENCE, MODEL_POSE_ANCHOR_SENTENCE)


def build_model_negative_prompt(model_name: str) -> str:
    return (
        f"{model_name} 禁止随机换脸、改变品种、改变毛色、改变体型、身份漂移，wrong breed, inconsistent identity, "
        f"{MODEL_REAL_PHOTO_NEGATIVE_PROMPT}"
    )


def _infer_species(breed: str) -> str:
    return "cat" if breed in {"德文猫", "无毛猫"} else "dog"


def _clean_model_name(value: str) -> str:
    return "".join("-" if char in '\\/:*?"<>|' else char for char in value).strip()


def _write_thumbnail(source: Path, target: Path) -> None:
    with Image.open(source) as image:
        thumbnail = image.convert("RGB")
        thumbnail.thumbnail((240, 240))
        target.parent.mkdir(parents=True, exist_ok=True)
        thumbnail.save(target)


def _move_to_deleted(model_root: Path, source: Path) -> None:
    deleted_root = model_root / "_deleted_assets"
    deleted_root.mkdir(parents=True, exist_ok=True)
    target = deleted_root / source.name
    index = 2
    while target.exists():
        target = deleted_root / f"{source.name}-{index}"
        index += 1
    shutil.move(str(source), str(target))
