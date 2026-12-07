from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import shutil

from PIL import Image


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".JPG", ".JPEG"}


@dataclass(slots=True)
class ScenePreset:
    scene_id: str
    label: str
    root: Path
    category: str
    note: str
    positive_prompt: str
    negative_prompt: str
    default_model_breed: str = ""
    enabled: bool = True
    variants: list[Path] = field(default_factory=list)


class ScenePresetStore:
    def create_from_reference(
        self,
        scene_root: Path,
        scene_name: str,
        category: str,
        note: str,
        image_paths: list[Path],
        default_model_breed: str = "",
        enabled: bool = True,
        overwrite: bool = False,
        scene_id: str | None = None,
    ) -> ScenePreset:
        return self.save(
            scene_root=scene_root,
            scene_name=scene_name,
            category=category,
            note=note,
            positive_prompt=build_scene_positive_prompt(scene_name, note),
            negative_prompt=build_scene_negative_prompt(scene_name),
            default_model_breed=default_model_breed,
            image_paths=image_paths,
            enabled=enabled,
            overwrite=overwrite,
            scene_id=scene_id,
        )

    def save(
        self,
        scene_root: Path,
        scene_name: str,
        category: str,
        note: str,
        positive_prompt: str,
        negative_prompt: str,
        default_model_breed: str,
        image_paths: list[Path],
        enabled: bool = True,
        overwrite: bool = False,
        scene_id: str | None = None,
    ) -> ScenePreset:
        clean_name = _clean_scene_name(scene_name)
        storage_id = _clean_scene_name(scene_id) if scene_id is not None else clean_name
        if not clean_name:
            raise ValueError("Scene name is required")
        if not positive_prompt.strip():
            raise ValueError(f"Scene prompt is required: {clean_name}")
        if not image_paths:
            raise ValueError(f"Scene image is required: {clean_name}")

        scene_dir = scene_root / storage_id
        manifest_path = scene_dir / "manifest.json"
        if manifest_path.exists() and not overwrite:
            raise ValueError(f"Scene already exists: {clean_name}")

        scene_dir.mkdir(parents=True, exist_ok=True)
        for stale_background in scene_dir.glob("background*"):
            if stale_background.is_file():
                stale_background.unlink()
        variants: list[Path] = []
        for index, image_path in enumerate(image_paths, start=1):
            self._validate_image(image_path)
            extension = _normalized_suffix(image_path)
            target_name = "background" if index == 1 else f"background-{index}"
            target = scene_dir / f"{target_name}{extension}"
            if image_path.resolve() != target.resolve():
                shutil.copy2(image_path, target)
            variants.append(target)
        _write_thumbnail(variants[0], scene_dir / "thumbnail.png")

        payload = {
            "scene_id": storage_id,
            "label": clean_name,
            "category": category,
            "note": note,
            "positive_prompt": positive_prompt.strip(),
            "negative_prompt": negative_prompt.strip(),
            "default_model_breed": default_model_breed,
            "enabled": enabled,
            "background_image": variants[0].name,
            "thumbnail_image": "thumbnail.png",
            "variants": [path.name for path in variants],
        }
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return ScenePreset(
            scene_id=storage_id,
            label=clean_name,
            root=scene_dir,
            category=category,
            note=note,
            positive_prompt=payload["positive_prompt"],
            negative_prompt=payload["negative_prompt"],
            default_model_breed=default_model_breed,
            enabled=enabled,
            variants=variants,
        )

    def load_all(self, scene_root: Path, include_disabled: bool = False) -> list[ScenePreset]:
        presets: list[ScenePreset] = []
        for manifest in sorted(scene_root.glob("*/manifest.json")):
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            enabled = bool(payload.get("enabled", True))
            if not enabled and not include_disabled:
                continue
            variant_names = payload.get("variants") or [payload.get("background_image", "background.png")]
            variants = [manifest.parent / str(name) for name in variant_names if name]
            presets.append(
                ScenePreset(
                    scene_id=str(payload["scene_id"]),
                    label=str(payload.get("label", payload["scene_id"])),
                    root=manifest.parent,
                    category=str(payload.get("category", "")),
                    note=str(payload.get("note", "")),
                    positive_prompt=str(payload.get("positive_prompt", "")),
                    negative_prompt=str(payload.get("negative_prompt", "")),
                    default_model_breed=str(payload.get("default_model_breed", "")),
                    enabled=enabled,
                    variants=variants,
                )
            )
        return presets

    def delete(self, scene_root: Path, scene_name: str) -> bool:
        clean_name = _clean_scene_name(scene_name.split("#", 1)[0])
        if not clean_name:
            return False
        moved = False
        deleted_root = scene_root / "_deleted_assets"
        deleted_root.mkdir(parents=True, exist_ok=True)
        scene_dir = scene_root / clean_name
        if scene_dir.exists():
            shutil.move(str(scene_dir), str(_unique_deleted_target(deleted_root / clean_name)))
            moved = True
        for scene_image in sorted(scene_root.glob(f"{clean_name}.*")):
            if scene_image.is_file() and scene_image.suffix in IMAGE_SUFFIXES:
                shutil.move(str(scene_image), str(_unique_deleted_target(deleted_root / scene_image.name)))
                moved = True
        return moved

    def permanently_delete(self, scene_root: Path, scene_name: str) -> bool:
        clean_name = _clean_scene_name(scene_name.split("#", 1)[0])
        if not clean_name:
            return False
        deleted = False
        scene_dir = scene_root / clean_name
        if scene_dir.exists() and scene_dir.is_dir():
            shutil.rmtree(scene_dir)
            deleted = True
        for scene_image in sorted(scene_root.glob(f"{clean_name}.*")):
            if scene_image.is_file() and scene_image.suffix in IMAGE_SUFFIXES:
                scene_image.unlink()
                deleted = True
        return deleted

    @staticmethod
    def _validate_image(image_path: Path) -> None:
        if image_path.suffix not in IMAGE_SUFFIXES:
            raise ValueError(f"Unsupported scene image format: {image_path}")
        try:
            with Image.open(image_path) as image:
                image.verify()
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Invalid scene image: {image_path}") from exc


def import_recommended_scenes(source_root: Path, scene_root: Path, rules_path: Path | None = None) -> list[ScenePreset]:
    source_root = source_root.expanduser()
    scene_root = scene_root.expanduser()
    style_library = _load_style_library(source_root / "场景风格解析库.json")
    markdown_scene_names = _extract_scene_names(rules_path) if rules_path else set()

    groups: dict[str, list[Path]] = {}
    prompt_sources: dict[str, dict[str, str]] = {}
    for image_path in sorted(path for path in source_root.iterdir() if path.is_file() and path.suffix in IMAGE_SUFFIXES):
        scene_name = _match_scene_name(image_path.stem, markdown_scene_names)
        renamed = _rename_source_image(image_path, scene_name, groups)
        groups.setdefault(scene_name, []).append(renamed)
        prompt_sources.setdefault(scene_name, _style_for(image_path.stem, scene_name, style_library))

    store = ScenePresetStore()
    imported: list[ScenePreset] = []
    for scene_name, image_paths in sorted(groups.items()):
        source_prompt = prompt_sources.get(scene_name, {})
        sorted_image_paths = sorted(image_paths, key=lambda path: _variant_sort_key(path, scene_name))
        imported.append(
            store.save(
                scene_root=scene_root,
                scene_name=scene_name,
                category=_infer_category(scene_name),
                note=source_prompt.get("style_constraints", "保持场景光线、色调、布景和构图稳定"),
                positive_prompt=_build_positive_prompt(scene_name, source_prompt),
                negative_prompt=_build_negative_prompt(scene_name),
                default_model_breed=_default_model_for_scene(scene_name),
                image_paths=sorted_image_paths,
                enabled=True,
                overwrite=True,
            )
        )
    return imported


def _load_style_library(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {str(key): value for key, value in payload.get("scenes", {}).items()}


def _extract_scene_names(path: Path | None) -> set[str]:
    if path is None or not path.exists():
        return set()
    text = path.read_text(encoding="utf-8")
    return set(re.findall(r"场景\d+：([^<\n|]+)", text))


def _match_scene_name(stem: str, markdown_scene_names: set[str]) -> str:
    normalized_stem = re.sub(r"-\d+$", "", stem)
    alias_map = {
        "万圣节": "万圣节场景",
        "万圣节 (2)": "万圣节场景",
        "卧室景": "暖光卧室",
        "卧室": "卧室软垫区",
        "室内卧室": "阳光落地窗房间",
        "户外街景": "秋日街头",
        "唯美纯净婚礼氛围": "白纱花艺仪式区",
        "影棚纯色": "室内衣帽间",
    }
    if normalized_stem in alias_map:
        return alias_map[normalized_stem]
    if normalized_stem.endswith("场景"):
        return normalized_stem
    for scene_name in sorted(markdown_scene_names, key=len, reverse=True):
        if scene_name in normalized_stem:
            return scene_name
    compact_aliases = {
        "落日庭院": "落日浪漫庭院",
        "田园小花坡": "郊外田园小花坡",
        "街边步道": "街边日常步道",
        "奶油飘窗": "奶油飘窗",
        "户外露营": "户外露营",
        "日系文艺小巷": "日系文艺小巷",
        "童趣室内游乐角": "童趣室内游乐角",
        "复古书房": "复古书房",
        "美式复古庭院": "美式复古庭院",
    }
    for token, scene_name in compact_aliases.items():
        if token in normalized_stem:
            return scene_name
    return _clean_scene_name(normalized_stem)


def _rename_source_image(image_path: Path, scene_name: str, groups: dict[str, list[Path]]) -> Path:
    if image_path.stem == scene_name or re.fullmatch(rf"{re.escape(scene_name)}-\d+", image_path.stem):
        return image_path
    suffix = _normalized_suffix(image_path)
    index = len(groups.get(scene_name, [])) + 1
    base = scene_name if index == 1 else f"{scene_name}-{index}"
    target = image_path.with_name(f"{base}{suffix}")
    while target.exists() and target.resolve() != image_path.resolve():
        index += 1
        target = image_path.with_name(f"{scene_name}-{index}{suffix}")
    if image_path.resolve() != target.resolve():
        image_path.rename(target)
    return target


def _style_for(stem: str, scene_name: str, style_library: dict[str, dict[str, str]]) -> dict[str, str]:
    return style_library.get(stem) or style_library.get(scene_name.replace("场景", "")) or style_library.get(scene_name, {})


def _build_positive_prompt(scene_name: str, style_payload: dict[str, str]) -> str:
    base = _sanitize_scene_only_prompt(style_payload.get("positive_prompt", ""))
    constraints = _sanitize_scene_only_prompt(style_payload.get("style_constraints", ""))
    if not base:
        base = f"{scene_name}，主体出现在该场景中，固定背景元素、固定透视角度、统一光影和色调"
    consistency = "同一场景多次出图保持构图、光影、色调、背景元素和透视角度高度一致"
    return "，".join(part for part in [base, constraints, consistency] if part)


def _build_negative_prompt(scene_name: str) -> str:
    return build_scene_negative_prompt(scene_name)


def build_scene_positive_prompt(scene_name: str, note: str = "") -> str:
    location = f"{scene_name}，主体出现在该场景中"
    details = _sanitize_scene_only_prompt(note.strip())
    consistency = "固定背景元素、固定透视角度、统一光影和色调，同一场景多次出图保持构图、光影、色调、背景元素和透视角度高度一致"
    return "，".join(part for part in [location, details, consistency] if part)


def build_scene_negative_prompt(scene_name: str) -> str:
    return (
        f"{scene_name}中禁止随机改变背景结构，禁止新增无关背景道具，禁止改变固定透视角度，"
        "background blur, inconsistent lighting, inconsistent color tone, distorted background, cluttered scene"
    )


def _sanitize_scene_only_prompt(value: str) -> str:
    cleaned = value
    replacements = [
        ("商业宠物服饰电商摄影构图", "电商场景摄影构图"),
        ("商业宠物服装电商摄影构图", "电商场景摄影构图"),
        ("宠物服饰", ""),
        ("宠物服装", ""),
        ("宠物", ""),
        ("模特", ""),
        ("服饰", ""),
        ("服装", ""),
        ("犬", ""),
        ("猫", ""),
        ("狗狗", ""),
        ("腊肠", ""),
        ("贵宾", ""),
        ("吉娃娃", ""),
        ("比熊", ""),
        ("法斗", ""),
        ("德文", ""),
        ("品种", ""),
        ("换脸", ""),
        ("身份漂移", ""),
        ("apparel", ""),
        ("leash", ""),
        ("limbs", ""),
        ("anatomy", ""),
    ]
    for old, new in replacements:
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"，{2,}", "，", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ，")


def _infer_category(scene_name: str) -> str:
    if any(token in scene_name for token in ["万圣", "圣诞", "情人", "婚", "礼", "花艺", "仪式"]):
        return "节日"
    if any(token in scene_name for token in ["卧室", "飘窗", "书房", "衣帽间", "室内", "浴室", "榻榻米", "落地窗"]):
        return "室内"
    if any(token in scene_name for token in ["街", "庭院", "田园", "露营", "户外", "湖畔", "小径", "草坪", "小巷"]):
        return "户外"
    return "通用"


def _default_model_for_scene(scene_name: str) -> str:
    if any(token in scene_name for token in ["婚", "花艺", "连衣裙", "飘窗"]):
        return "贵宾"
    if any(token in scene_name for token in ["童趣", "书房"]):
        return "比熊"
    if any(token in scene_name for token in ["万圣", "情人", "街", "露营"]):
        return "腊肠"
    return ""


def _clean_scene_name(value: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]", "-", value).strip()


def _unique_deleted_target(target: Path) -> Path:
    if not target.exists():
        return target
    index = 2
    while True:
        candidate = target.with_name(f"{target.stem}-{index}{target.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def _normalized_suffix(path: Path) -> str:
    suffix = path.suffix.lower()
    return ".jpg" if suffix == ".jpeg" else suffix


def _write_thumbnail(source: Path, target: Path) -> None:
    with Image.open(source) as image:
        thumbnail = image.convert("RGB")
        thumbnail.thumbnail((240, 240))
        target.parent.mkdir(parents=True, exist_ok=True)
        thumbnail.save(target)


def _variant_sort_key(path: Path, scene_name: str) -> tuple[int, str]:
    if path.stem == scene_name:
        return (0, path.name)
    match = re.fullmatch(rf"{re.escape(scene_name)}-(\d+)", path.stem)
    if match:
        return (int(match.group(1)), path.name)
    return (999, path.name)
