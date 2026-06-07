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
    for source, target_name in zip(images, STANDARD_NAMES, strict=True):
        shutil.copy2(source, target_dir / target_name)
    return PreparedInputBundle(product_name=raw_product_dir.name, input_root=target_dir)
