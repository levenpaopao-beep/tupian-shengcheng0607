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
    note: str = ""
    enabled: bool = True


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
        self._validate_image(reference_image)
        if back_image is not None:
            self._validate_image(back_image)
        if side_image is not None:
            self._validate_image(side_image)

        model_dir = model_root / clean_species / clean_breed / clean_name
        manifest_path = model_dir / "manifest.json"
        if manifest_path.exists() and not overwrite:
            raise ValueError(f"Model already exists: {clean_name}")

        model_dir.mkdir(parents=True, exist_ok=True)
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

        model_prompt = positive_prompt.strip() or build_model_positive_prompt(clean_name, clean_species, clean_breed, note)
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
            "reference_image": "reference.png",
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


def build_model_positive_prompt(model_name: str, species: str, breed: str, note: str = "") -> str:
    species_label = "猫咪" if species == "cat" else "狗狗"
    identity = f"{model_name}，固定{species_label}模特，品种：{breed}"
    consistency = "保持五官、毛色、体型、毛发纹理和参考形象一致，不随机改变身份特征"
    return "，".join(part for part in [identity, note.strip(), consistency] if part)


def build_model_negative_prompt(model_name: str) -> str:
    return f"{model_name} 禁止随机换脸、改变品种、改变毛色、改变体型、身份漂移，wrong breed, inconsistent identity"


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
