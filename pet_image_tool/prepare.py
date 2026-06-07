from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil


STANDARD_NAMES = [
    "product_front.png",
    "product_side.png",
    "product_back.png",
    "model_back.png",
    "model_side.png",
    "model_front.png",
]

NAMED_VIEW_RULES = [
    ("product_front.png", ("架子", "正背")),
    ("product_side.png", ("架子", "背侧")),
    ("product_back.png", ("架子", "胸前")),
    ("model_front.png", ("模特", "正面")),
    ("model_side.png", ("模特", "侧面")),
    ("model_back.png", ("模特", "侧背")),
]


@dataclass(slots=True)
class PreparedInputBundle:
    product_name: str
    input_root: Path


def prepare_product_folder(raw_product_dir: Path, prepared_root: Path) -> PreparedInputBundle:
    images = []
    for pattern in ("*.png", "*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.webp"):
        images.extend(raw_product_dir.glob(pattern))
    images = sorted(images, key=lambda item: item.name)
    if len(images) != 6:
        raise ValueError(f"Expected exactly 6 raw images in {raw_product_dir}, found {len(images)}")

    target_dir = prepared_root / raw_product_dir.name
    target_dir.mkdir(parents=True, exist_ok=True)
    mapping = _map_named_views(images) or dict(zip(STANDARD_NAMES, images, strict=True))
    for target_name in STANDARD_NAMES:
        source = mapping[target_name]
        shutil.copy2(source, target_dir / target_name)
    return PreparedInputBundle(product_name=raw_product_dir.name, input_root=target_dir)


def _map_named_views(images: list[Path]) -> dict[str, Path] | None:
    mapping: dict[str, Path] = {}
    for target_name, required_tokens in NAMED_VIEW_RULES:
        matches = [image for image in images if all(token in image.stem for token in required_tokens)]
        if len(matches) != 1:
            return None
        mapping[target_name] = matches[0]
    return mapping
