from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from .view_classifier import CLIPViewClassifier


STANDARD_NAMES = [
    "model_front.png",
    "model_side.png",
    "model_back.png",
]

NAMED_VIEW_RULES = {
    "model_front.png": (("真狗", "模特", "狗狗", "实拍", "正面", "front"), ("正面", "front")),
    "model_side.png": (("真狗", "模特", "狗狗", "实拍", "侧面", "侧身", "side"), ("侧面", "侧身", "side")),
    "model_back.png": (("真狗", "模特", "狗狗", "实拍", "背面", "背后", "后面", "back"), ("背面", "背后", "后面", "back")),
}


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
    if len(images) not in {3, 6}:
        raise ValueError(f"Expected exactly 3 true-dog worn images in {raw_product_dir}, found {len(images)}")

    target_dir = prepared_root / raw_product_dir.name
    target_dir.mkdir(parents=True, exist_ok=True)
    mapping = _map_standard_views(images) or _map_named_views(images)
    report = None
    if mapping is not None:
        report = _fallback_report(mapping, decision_source="filename")
    else:
        classifier = classifier or _default_classifier()
        report = _build_view_report(images, classifier)
        mapping = _mapping_from_report(images, report)
    for target_name in STANDARD_NAMES:
        source = mapping[target_name]
        shutil.copy2(source, target_dir / target_name)
    report_path = target_dir / "view_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return PreparedInputBundle(product_name=raw_product_dir.name, input_root=target_dir, view_report_path=report_path)


def _map_standard_views(images: list[Path]) -> dict[str, Path] | None:
    by_name = {image.name: image for image in images}
    if not all(name in by_name for name in STANDARD_NAMES):
        return None
    return {name: by_name[name] for name in STANDARD_NAMES}


def _map_named_views(images: list[Path]) -> dict[str, Path] | None:
    mapping: dict[str, Path] = {}
    for target_name, (subject_tokens, view_tokens) in NAMED_VIEW_RULES.items():
        matches = [
            image
            for image in images
            if _stem_contains_any(image, subject_tokens) and _stem_contains_any(image, view_tokens)
        ]
        if len(matches) != 1:
            return None
        mapping[target_name] = matches[0]
    return mapping


def _stem_contains_any(image: Path, tokens: tuple[str, ...]) -> bool:
    stem = image.stem.lower()
    return any(token.lower() in stem for token in tokens)


def _build_view_report(images: list[Path], classifier) -> dict | None:
    try:
        return classifier.classify_bundle(images)
    except Exception as exc:
        raise ValueError(f"视觉识别失败，无法自动判断正反面，请安装视觉识别依赖或在网页中手动指定真狗正面/侧面/背面三张图: {exc}") from exc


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
        if view not in {"front", "side", "back"}:
            raise ValueError(f"视角判定失败: {image.name} 的判定值无效")
        if subject not in {"model", "product"}:
            raise ValueError(f"视角判定失败: {image.name} 的主体判定值无效")
        grouped.setdefault((subject, view), []).append(image)

    expected = [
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
