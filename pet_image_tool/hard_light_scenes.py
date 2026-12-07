from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from PIL import Image


HARD_LIGHT_SCENE_CATEGORY = "纯色硬光棚拍"
HARD_LIGHT_SCENE_VERSION = 1
SOLID_BACKGROUND_SIZE = (2048, 2048)


@dataclass(frozen=True, slots=True)
class SolidHardLightSceneSpec:
    scene_id: str
    color_name: str
    color_hex: str
    preview_file: str


SOLID_HARD_LIGHT_SCENES = (
    SolidHardLightSceneSpec("纯色硬光棚拍-贵族蓝", "贵族蓝", "#173F73", "royal-blue.png"),
    SolidHardLightSceneSpec("纯色硬光棚拍-果绿", "果绿", "#A8D637", "fruit-green.png"),
    SolidHardLightSceneSpec("纯色硬光棚拍-粉色", "粉色", "#F3A4B5", "fashion-pink.png"),
    SolidHardLightSceneSpec("纯色硬光棚拍-白色", "白色", "#FFFFFF", "clean-white.png"),
    SolidHardLightSceneSpec("纯色硬光棚拍-灰色", "灰色", "#9A9A9A", "neutral-gray.png"),
)


def ensure_solid_hard_light_scene_presets(scene_root: Path) -> list[Path]:
    """Create the five built-in solid hard-light presets without using AI generation."""
    scene_root = scene_root.expanduser()
    scene_root.mkdir(parents=True, exist_ok=True)
    preview_root = Path(__file__).resolve().parent / "builtin_assets" / "hard_light_previews"
    manifests: list[Path] = []

    for spec in SOLID_HARD_LIGHT_SCENES:
        scene_dir = scene_root / spec.scene_id
        scene_dir.mkdir(parents=True, exist_ok=True)
        background_path = scene_dir / "background.png"
        thumbnail_path = scene_dir / "thumbnail.png"
        manifest_path = scene_dir / "manifest.json"

        if not background_path.exists():
            Image.new("RGB", SOLID_BACKGROUND_SIZE, spec.color_hex).save(background_path, optimize=True)

        preview_path = preview_root / spec.preview_file
        if not thumbnail_path.exists():
            if not preview_path.exists():
                raise FileNotFoundError(f"缺少纯色硬光棚拍参考示意图：{preview_path}")
            shutil.copy2(preview_path, thumbnail_path)

        if not manifest_path.exists():
            manifest_path.write_text(
                json.dumps(_manifest_payload(spec), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        manifests.append(manifest_path)

    return manifests


def _manifest_payload(spec: SolidHardLightSceneSpec) -> dict:
    return {
        "scene_id": spec.scene_id,
        "label": spec.scene_id,
        "category": HARD_LIGHT_SCENE_CATEGORY,
        "preset_type": "solid_hard_light",
        "preset_version": HARD_LIGHT_SCENE_VERSION,
        "background_color": spec.color_hex,
        "note": _scene_note(spec),
        "positive_prompt": _positive_prompt(spec),
        "negative_prompt": _negative_prompt(spec),
        "default_model_breed": "",
        "enabled": True,
        "background_image": "background.png",
        "thumbnail_image": "thumbnail.png",
        "variants": ["background.png"],
    }


def _scene_note(spec: SolidHardLightSceneSpec) -> str:
    return (
        f"{HARD_LIGHT_SCENE_CATEGORY}，背景与地面统一为{spec.color_name}（{spec.color_hex}）；"
        "缩略图仅用于展示宠物穿衣后的硬光效果，正式出图使用无主体纯色色卡。"
    )


def _positive_prompt(spec: SolidHardLightSceneSpec) -> str:
    return (
        f"{spec.scene_id}，主体出现在无缝纯色摄影棚中，背景与地面统一为{spec.color_name}（{spec.color_hex}），"
        "背景自然延展到整张图边缘，无墙角线、无地平线、无纹理、无道具、无文字、无品牌标识；"
        "单一硬光从画面左前上方约35度照射，主体右后方形成边缘清晰、方向统一的落地阴影，"
        "明暗反差强，使用少量环境补光保留真实宠物毛发和服装面料细节；"
        "服装颜色保持真实，不受背景颜色污染，商业时尚杂志棚拍质感；"
        "主体居中，完整露出耳朵和脚，固定相机高度、光线方向、阴影方向、主体比例和构图。"
    )


def _negative_prompt(spec: SolidHardLightSceneSpec) -> str:
    return (
        f"{spec.scene_id}禁止柔光、漫射光、平均光、平光、多个主光、多个方向阴影、阴影边缘模糊，"
        "禁止渐变背景、聚光圆斑、投影图案、墙角线、地平线、背景纹理、道具、文字、Logo、品牌标识、水印和边框，"
        "禁止服装偏色、背景色污染毛发、白毛过曝、黑色服装死黑、裁切耳朵或脚，"
        "soft light, diffused light, flat lighting, multiple shadows, blurry shadow, gradient backdrop, props, text, logo, watermark"
    )
