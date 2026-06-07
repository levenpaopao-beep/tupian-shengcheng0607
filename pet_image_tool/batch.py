from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


REQUIRED_INPUTS = {
    "product_front.png",
    "product_back.png",
    "product_side.png",
    "model_front.png",
    "model_back.png",
    "model_side.png",
}


@dataclass(slots=True)
class ProductInputBundle:
    product_name: str
    input_root: Path


def discover_product_inputs(batch_root: Path) -> list[ProductInputBundle]:
    bundles: list[ProductInputBundle] = []
    for child in sorted(batch_root.iterdir()):
        if not child.is_dir():
            continue
        present = {item.name for item in child.iterdir() if item.is_file()}
        if REQUIRED_INPUTS.issubset(present):
            bundles.append(ProductInputBundle(product_name=child.name, input_root=child))
    return bundles
