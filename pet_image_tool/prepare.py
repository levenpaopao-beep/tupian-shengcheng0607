from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from .view_classifier import CLIPViewClassifier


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
    view_report_path: Path


def prepare_product_folder(raw_product_dir: Path, prepared_root: Path, classifier=None) -> PreparedInputBundle:
    images = []
    for pattern in ("*.png", "*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.webp"):
        images.extend(raw_product_dir.glob(pattern))
    images = sorted(images, key=lambda item: item.name)
    if len(images) != 6:
        raise ValueError(f"Expected exactly 6 raw images in {raw_product_dir}, found {len(images)}")

    target_dir = prepared_root / raw_product_dir.name
    target_dir.mkdir(parents=True, exist_ok=True)
    classifier = classifier or _default_classifier()
    report = _build_view_report(images, classifier)
    mapping = _mapping_from_report(images, report)
    if mapping is None:
        mapping = _map_named_views(images)
        if mapping is None:
            mapping = dict(zip(STANDARD_NAMES, images, strict=True))
        report = _fallback_report(mapping, decision_source="filename_or_legacy_order")
    for target_name in STANDARD_NAMES:
        source = mapping[target_name]
        shutil.copy2(source, target_dir / target_name)
    report_path = target_dir / "view_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return PreparedInputBundle(product_name=raw_product_dir.name, input_root=target_dir, view_report_path=report_path)


def _map_named_views(images: list[Path]) -> dict[str, Path] | None:
    mapping: dict[str, Path] = {}
    for target_name, required_tokens in NAMED_VIEW_RULES:
        matches = [image for image in images if all(token in image.stem for token in required_tokens)]
        if len(matches) != 1:
            return None
        mapping[target_name] = matches[0]
    return mapping


def _build_view_report(images: list[Path], classifier) -> dict | None:
    try:
        return classifier.classify_bundle(images)
    except Exception:
        return None


def _mapping_from_report(images: list[Path], report: dict | None) -> dict[str, Path] | None:
    if not report:
        return None
    subjects = report.get("subjects", {})
    if len(subjects) != len(images):
        raise ValueError("视角判定失败: 图像分类结果不完整")

    grouped: dict[tuple[str, str], list[Path]] = {}
    for image in images:
        item = subjects.get(str(image))
        if item is None:
            raise ValueError(f"视角判定失败: 缺少 {image.name} 的判定结果")
        subject = item.get("subject")
        view = item.get("view")
        if subject not in {"product", "model"} or view not in {"front", "side", "back"}:
            raise ValueError(f"视角判定失败: {image.name} 的判定值无效")
        grouped.setdefault((subject, view), []).append(image)

    expected = [
        ("product", "front", "product_front.png"),
        ("product", "side", "product_side.png"),
        ("product", "back", "product_back.png"),
        ("model", "front", "model_front.png"),
        ("model", "side", "model_side.png"),
        ("model", "back", "model_back.png"),
    ]
    mapping: dict[str, Path] = {}
    for subject, view, target_name in expected:
        matches = grouped.get((subject, view), [])
        if len(matches) != 1:
            raise ValueError(f"视角判定失败: {subject}-{view} 需要且只能有 1 张，实际 {len(matches)} 张")
        mapping[target_name] = matches[0]
    return mapping


def _fallback_report(mapping: dict[str, Path], decision_source: str) -> dict:
    reverse = {str(path): target for target, path in mapping.items()}
    subjects: dict[str, dict[str, str | float]] = {}
    for source, target in reverse.items():
        subject, view = target.replace(".png", "").split("_", 1)
        subjects[source] = {
            "subject": "model" if subject == "model" else "product",
            "view": view,
            "score": 0.0,
            "subject_score": 0.0,
            "decision_source": decision_source,
        }
    return {"subjects": subjects}


def _default_classifier():
    return CLIPViewClassifier()
