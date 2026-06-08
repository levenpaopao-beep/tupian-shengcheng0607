from __future__ import annotations

from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import default
from itertools import permutations
import json
import mimetypes
import shutil
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib import request

from PIL import Image

from .asset_registry import AssetRegistry
from .config import load_config
from .model_presets import ModelPresetStore
from .models import AppConfig, RenderSelection
from .scene_presets import ScenePresetStore
from .service import PipelineService
from .workflow_requirements import production_requirement_issues


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
PRODUCT_MAPPING_FILENAME = ".pet_image_mapping.json"
REQUIRED_VIEWS = {
    "product_front": "正面",
    "product_back": "背面",
    "product_side": "侧面",
    "model_front": "模特正面",
    "model_back": "模特背面",
    "model_side": "模特侧面",
}


@dataclass(slots=True)
class WebRunState:
    running: bool = False
    stop_requested: bool = False
    status: str = "待开始"
    progress_current: int = 0
    progress_total: int = 0
    summary: str = ""
    error: str = ""


@dataclass(slots=True)
class WebAppState:
    config: AppConfig
    config_path: Path | None = None
    service: PipelineService = field(default_factory=PipelineService)
    run_state: WebRunState = field(default_factory=WebRunState)
    lock: Lock = field(default_factory=Lock)


def scan_asset_libraries(config: AppConfig) -> dict[str, list[dict[str, str]]]:
    return {
        "models": _scan_models(
            config.model_library_path,
            config.log_root / "model_thumbnail_cache.json",
            _read_prompt_library(config.model_library_path / "模特风格解析库.json", "models"),
        ),
        "scenes": _scan_scenes(
            config.scene_library_path,
            _read_prompt_library(config.scene_library_path / "场景风格解析库.json", "scenes"),
        ),
    }


def scan_product_root(root: Path, classifier=None, use_visual_classifier: bool = True) -> list[dict]:
    if not root.exists():
        return []
    products = []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        images = _image_files(child)
        by_stem = {image.stem: image for image in images}
        manual_views = _manual_mapped_views(child, images)
        inferred_views = _infer_raw_views(images)
        has_standard_names = any(key in by_stem for key in REQUIRED_VIEWS)
        visual_views, visual_error = ({}, "")
        if not inferred_views and not has_standard_names and images and use_visual_classifier:
            visual_views, visual_error = _visual_classify_views(images, classifier)
        elif not inferred_views and not has_standard_names and images:
            visual_error = "未按标准命名，已跳过视觉识别以保持页面响应"
        views = {}
        missing = []
        source_mode = "unknown"
        for key, label in REQUIRED_VIEWS.items():
            image = manual_views.get(key)
            if image is not None:
                source_mode = "manual_mapping"
            elif key in by_stem:
                image = by_stem[key]
                if source_mode != "manual_mapping":
                    source_mode = "standard"
            elif key in inferred_views:
                image = inferred_views[key]
                if source_mode not in {"manual_mapping", "standard"}:
                    source_mode = "inferred_raw"
            elif key in visual_views:
                image = visual_views[key]
                if source_mode not in {"manual_mapping", "standard", "inferred_raw"}:
                    source_mode = "visual_ai"
            if image is None:
                missing.append(key)
                views[key] = {"label": label, "thumbnail": "", "path": "", "present": False}
            else:
                views[key] = {
                    "label": label,
                    "thumbnail": _media_url(image),
                    "path": str(image),
                    "present": True,
                }
        products.append(
            {
                "name": child.name,
                "path": str(child),
                "complete": not missing,
                "missing": missing,
                "image_count": len(images),
                "source_mode": "visual_failed"
                if visual_error and missing and use_visual_classifier
                else "needs_manual_mapping"
                if visual_error and missing
                else source_mode,
                "recognition_error": visual_error,
                "images": _product_image_payload(images),
                "mapping": {key: str(path) for key, path in manual_views.items()},
                "views": views,
            }
        )
    return products


def save_product_view_mapping(root: Path, product_name: str, mapping: dict[str, str]) -> Path:
    product_root = (root / product_name).expanduser()
    if not product_root.exists() or not product_root.is_dir():
        raise ValueError(f"product folder not found: {product_name}")
    missing = [key for key in REQUIRED_VIEWS if not str(mapping.get(key, "")).strip()]
    if missing:
        raise ValueError(f"missing required view mapping: {', '.join(missing)}")

    payload = {"views": {}}
    product_root_resolved = product_root.resolve()
    for key in REQUIRED_VIEWS:
        source = Path(str(mapping[key])).expanduser()
        if not source.is_absolute():
            source = product_root / source
        source = source.resolve()
        if source.suffix.lower() not in IMAGE_SUFFIXES or not source.exists() or not source.is_file():
            raise ValueError(f"mapped image not found: {key}")
        try:
            source.relative_to(product_root_resolved)
        except ValueError as exc:
            raise ValueError(f"mapped image must be inside product folder: {key}") from exc
        payload["views"][key] = str(source.relative_to(product_root_resolved))

    target = product_root / PRODUCT_MAPPING_FILENAME
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def prepare_web_batch_root(raw_root: Path, prepared_root: Path, classifier=None) -> Path:
    if prepared_root.exists():
        shutil.rmtree(prepared_root)
    prepared_root.mkdir(parents=True, exist_ok=True)
    for product in scan_product_root(raw_root, classifier=classifier):
        if not product["complete"]:
            continue
        target = prepared_root / product["name"]
        target.mkdir(parents=True, exist_ok=True)
        for key in REQUIRED_VIEWS:
            source = Path(product["views"][key]["path"])
            destination = target / f"{key}.png"
            _copy_as_png(source, destination)
    return prepared_root


def build_api_payload(state: WebAppState) -> dict:
    workflow_issues = production_requirement_issues(state.config.workflow_template_path)
    return {
        "config": {
            "model_library_path": str(state.config.model_library_path),
            "scene_library_path": str(state.config.scene_library_path),
            "output_root": str(state.config.output_root),
            "workflow_template_path": str(state.config.workflow_template_path),
        },
        "workflow_readiness": {
            "ready": not workflow_issues,
            "issues": [{"code": issue.code, "message": issue.message} for issue in workflow_issues],
        },
        "libraries": scan_asset_libraries(state.config),
        "run": _run_state_payload(state),
        "review": _load_review_payload(state.config),
    }


def launch_web_app(config_path: Path, host: str = "127.0.0.1", port: int = 8765) -> None:  # pragma: no cover
    state = WebAppState(config=load_config(config_path), config_path=config_path)
    handler = _make_handler(state)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Web UI running at http://{host}:{port}")
    server.serve_forever()


def _scan_models(root: Path, cache_path: Path | None = None, prompt_payloads: dict[str, dict] | None = None) -> list[dict[str, str]]:
    if not root.exists():
        return []
    prompt_payloads = prompt_payloads or {}
    cache = _read_thumbnail_cache(cache_path)
    updated_cache = dict(cache)
    items = []
    manifest_roots: set[Path] = set()
    for preset in ModelPresetStore().load_all(root):
        manifest_roots.add(preset.root)
        thumbnail = preset.thumbnail_image if preset.thumbnail_image and preset.thumbnail_image.exists() else preset.reference_image
        item = {
            "id": preset.model_id,
            "name": preset.breed,
            "label": preset.label,
            "breed": preset.breed,
            "species": preset.species,
            "thumbnail": _media_url(thumbnail),
            "path": str(preset.root),
            "preset": True,
            "prompt": preset.positive_prompt,
            "negative_prompt": preset.negative_prompt,
            "note": preset.note,
            "front": _media_url(preset.reference_image),
            "back": "",
            "side": "",
        }
        manifest = preset.root / "manifest.json"
        if manifest.exists():
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            view_images = payload.get("view_images", {})
            item["back"] = _media_url(preset.root / str(view_images.get("back"))) if view_images.get("back") else ""
            item["side"] = _media_url(preset.root / str(view_images.get("side"))) if view_images.get("side") else ""
        items.append(item)
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        if child.name in {"dog", "cat", "_deleted_assets"}:
            continue
        if child in manifest_roots:
            continue
        image = _cached_model_thumbnail(child, cache) or select_model_thumbnail(child)
        if image is None:
            continue
        prompt_payload = prompt_payloads.get(image.stem, prompt_payloads.get(child.name, {}))
        normalized_breed = AssetRegistry._normalize_breed(child.name) or child.name
        updated_cache[child.name] = {"signature": _image_signature(child), "thumbnail": str(image)}
        items.append(
            {
                "id": image.stem,
                "name": normalized_breed,
                "label": child.name,
                "breed": normalized_breed,
                "species": "dog",
                "thumbnail": _media_url(image),
                "path": str(child),
                "preset": False,
                "prompt": str(prompt_payload.get("positive_prompt", "")),
                "negative_prompt": str(prompt_payload.get("negative_prompt", "")),
                "note": str(prompt_payload.get("style_constraints", "")),
                "front": _media_url(image),
                "back": "",
                "side": "",
            }
        )
    if cache_path is not None and updated_cache != cache:
        _write_thumbnail_cache(cache_path, updated_cache)
    return sorted(items, key=lambda item: item["label"])


def _scan_scenes(root: Path, prompt_payloads: dict[str, dict] | None = None) -> list[dict[str, str]]:
    if not root.exists():
        return []
    prompt_payloads = prompt_payloads or {}
    items = []
    manifest_scene_ids: set[str] = set()
    for preset in ScenePresetStore().load_all(root):
        manifest_scene_ids.add(preset.scene_id)
        thumbnail = preset.root / "thumbnail.png"
        if not thumbnail.exists() and preset.variants:
            thumbnail = preset.variants[0]
        items.append(
            {
                "id": preset.scene_id,
                "name": preset.scene_id,
                "label": preset.label,
                "thumbnail": _media_url(thumbnail),
                "path": str(preset.root),
                "preset": True,
                "prompt": preset.positive_prompt,
                "negative_prompt": preset.negative_prompt,
                "note": preset.note,
                "category": preset.category,
            }
        )
    for image in _image_files(root):
        name = image.parent.name if image.stem.startswith("background") and image.parent != root else image.stem
        if name in manifest_scene_ids or image.parent.name in manifest_scene_ids or image.parts[-2] == "_deleted_assets":
            continue
        prompt_payload = _prompt_payload_for(prompt_payloads, name, image.stem)
        items.append(
            {
                "id": name,
                "name": name,
                "label": name,
                "thumbnail": _media_url(image),
                "path": str(image),
                "preset": False,
                "prompt": str(prompt_payload.get("positive_prompt", "")),
                "negative_prompt": str(prompt_payload.get("negative_prompt", "")),
                "note": str(prompt_payload.get("style_constraints", "")),
                "category": "",
            }
        )
    return sorted(items, key=lambda item: item["name"])


def _read_prompt_library(path: Path, top_key: str) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    entries = payload.get(top_key, payload)
    return {str(key): value for key, value in entries.items() if isinstance(value, dict)} if isinstance(entries, dict) else {}


def _prompt_payload_for(prompt_payloads: dict[str, dict], *keys: str) -> dict:
    for key in keys:
        if key in prompt_payloads:
            return prompt_payloads[key]
        if "-" in key:
            base, suffix = key.rsplit("-", 1)
            if suffix.isdigit() and f"{base}#{suffix}" in prompt_payloads:
                return prompt_payloads[f"{base}#{suffix}"]
    return {}


def _cached_model_thumbnail(root: Path, cache: dict) -> Path | None:
    entry = cache.get(root.name)
    if not isinstance(entry, dict):
        return None
    if entry.get("signature") != _image_signature(root):
        return None
    thumbnail = Path(str(entry.get("thumbnail", "")))
    if thumbnail.exists():
        return thumbnail
    return None


def _read_thumbnail_cache(cache_path: Path | None) -> dict:
    if cache_path is None or not cache_path.exists():
        return {}
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_thumbnail_cache(cache_path: Path, payload: dict) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _image_signature(root: Path) -> str:
    return "|".join(f"{image.name}:{image.stat().st_size}" for image in _image_files(root))


def select_model_thumbnail(root: Path, classifier=None) -> Path | None:
    images = _image_files(root)
    if not images:
        return None
    front_tokens = ("正面", "front", "自然表情", "展示图")
    back_tokens = ("背面", "侧面", "侧背", "back", "side")
    front_candidates = [
        image
        for image in images
        if any(token.lower() in image.name.lower() for token in front_tokens)
        and not any(token.lower() in image.name.lower() for token in back_tokens)
    ]
    if front_candidates:
        return front_candidates[0]
    if classifier is not None:
        visual_front = _visual_model_front_image(images, classifier)
        if visual_front is not None:
            return visual_front
    non_back_candidates = [image for image in images if not any(token.lower() in image.name.lower() for token in back_tokens)]
    return (non_back_candidates or images)[0]


def _visual_model_front_image(images: list[Path], classifier=None) -> Path | None:
    if classifier is None:
        return None
    try:
        report = classifier.classify_bundle(images)
    except Exception:  # noqa: BLE001
        return None
    subjects = report.get("subjects", {})
    candidates: list[tuple[float, Path]] = []
    for image in images:
        item = subjects.get(str(image), {})
        if item.get("subject") != "model":
            continue
        view_scores = item.get("view_scores") or {}
        if item.get("view") == "front" or view_scores.get("front"):
            score = float(view_scores.get("front", item.get("score", 0.0)))
            candidates.append((score, image))
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: item[0], reverse=True)[0][1]


def _image_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(
        [path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES],
        key=lambda item: str(item),
    )


def _product_image_payload(images: list[Path]) -> list[dict[str, str]]:
    return [{"name": image.name, "path": str(image), "thumbnail": _media_url(image)} for image in images]


def _manual_mapped_views(product_root: Path, images: list[Path]) -> dict[str, Path]:
    mapping_path = product_root / PRODUCT_MAPPING_FILENAME
    if not mapping_path.exists():
        return {}
    try:
        payload = json.loads(mapping_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    view_payload = payload.get("views", payload)
    if not isinstance(view_payload, dict):
        return {}

    available = {image.resolve(): image for image in images}
    mapped: dict[str, Path] = {}
    for key in REQUIRED_VIEWS:
        value = str(view_payload.get(key, "")).strip()
        if not value:
            continue
        source = Path(value).expanduser()
        if not source.is_absolute():
            source = product_root / source
        image = available.get(source.resolve())
        if image is not None:
            mapped[key] = image
    return mapped


def _infer_raw_views(images: list[Path]) -> dict[str, Path]:
    buckets = {
        "front": sorted([image for image in images if "正面" in image.name], key=lambda item: item.name),
        "back": sorted([image for image in images if "背面" in image.name], key=lambda item: item.name),
        "side": sorted([image for image in images if "侧面" in image.name], key=lambda item: item.name),
    }
    result = {}
    for view, pair in buckets.items():
        if len(pair) < 2:
            continue
        result[f"product_{view}"] = pair[0]
        result[f"model_{view}"] = pair[1]
    return result


def _visual_classify_views(images: list[Path], classifier=None) -> tuple[dict[str, Path], str]:
    try:
        classifier = classifier or _default_visual_classifier()
        report = classifier.classify_bundle(images)
        subjects = report.get("subjects", {})
        by_subject: dict[str, list[tuple[Path, dict]]] = {"product": [], "model": []}
        for image in images:
            item = subjects.get(str(image), {})
            subject = item.get("subject")
            if subject not in by_subject:
                return {}, f"视觉识别主体无效: {image.name}"
            by_subject[subject].append((image, item))

        if len(by_subject["product"]) != 3 or len(by_subject["model"]) != 3:
            return {}, "视觉识别需要 3 张产品图和 3 张模特图，请人工检查素材"

        grouped = {}
        for subject, items in by_subject.items():
            assigned = _assign_views_by_scores(items)
            for view, image in assigned.items():
                grouped[f"{subject}_{view}"] = image

        missing = [key for key in REQUIRED_VIEWS if key not in grouped]
        if missing:
            return {}, f"视觉识别缺少: {', '.join(missing)}"
        return grouped, ""
    except Exception as exc:  # noqa: BLE001
        return {}, f"视觉识别失败: {exc}"


def _default_visual_classifier():
    from .view_classifier import CLIPViewClassifier

    return CLIPViewClassifier()


def _assign_views_by_scores(items: list[tuple[Path, dict]]) -> dict[str, Path]:
    views = ["front", "back", "side"]
    direct = {item.get("view"): image for image, item in items}
    if set(direct) == set(views):
        return {view: direct[view] for view in views}

    best_score = float("-inf")
    best_mapping: dict[str, Path] = {}
    for ordered_views in permutations(views):
        score = 0.0
        mapping: dict[str, Path] = {}
        for (image, item), view in zip(items, ordered_views, strict=True):
            view_scores = item.get("view_scores") or {}
            score += float(view_scores.get(view, 0.0))
            mapping[view] = image
        if score > best_score:
            best_score = score
            best_mapping = mapping
    return best_mapping


def _copy_as_png(source: Path, destination: Path) -> None:
    if source.suffix.lower() == ".png":
        shutil.copyfile(source, destination)
        return
    with Image.open(source) as image:
        image.convert("RGB").save(destination)


def _media_url(path: Path) -> str:
    return f"/media?path={quote(str(path))}"


def _run_state_payload(state: WebAppState) -> dict:
    with state.lock:
        return {
            "running": state.run_state.running,
            "stop_requested": state.run_state.stop_requested,
            "status": state.run_state.status,
            "progress_current": state.run_state.progress_current,
            "progress_total": state.run_state.progress_total,
            "summary": state.run_state.summary,
            "error": state.run_state.error,
        }


def _is_starter_workflow(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    return bool(payload.get("starter_only"))


def _production_workflow_block_message(path: Path) -> str:
    issues = production_requirement_issues(path)
    if not issues:
        return ""
    return "；".join(issue.message for issue in issues)


def _interrupt_comfyui(workflow_template_path: Path) -> None:
    if not workflow_template_path.exists():
        return
    try:
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    if workflow.get("engine_mode") != "comfyui_http":
        return
    endpoint = str(workflow.get("endpoint", "http://127.0.0.1:8188/prompt"))
    base_url = endpoint.rsplit("/", 1)[0]
    req = request.Request(f"{base_url}/interrupt", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=3):
            pass
    except Exception:  # noqa: BLE001
        return


def parse_form_data(headers, body: bytes, upload_root: Path) -> tuple[dict[str, str], dict[str, Path]]:
    upload_root.mkdir(parents=True, exist_ok=True)
    content_type = headers.get("content-type", "")
    if content_type.startswith("application/x-www-form-urlencoded"):
        values = parse_qs(body.decode("utf-8"), keep_blank_values=True)
        return {key: value[0] if value else "" for key, value in values.items()}, {}

    raw = f"Content-Type: {content_type}\r\n\r\n".encode("utf-8") + body
    message = BytesParser(policy=default).parsebytes(raw)
    fields: dict[str, str] = {}
    files: dict[str, Path] = {}
    if not message.is_multipart():
        return fields, files

    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename:
            suffix = Path(filename).suffix or ".png"
            target = Path(tempfile.mkstemp(prefix=f"{name}-", suffix=suffix, dir=upload_root)[1])
            target.write_bytes(payload)
            files[name] = target
        else:
            fields[name] = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return fields, files


def _load_review_payload(config: AppConfig) -> dict:
    manifest_path = config.log_root / "review_manifest.json"
    if not manifest_path.exists():
        return {"manifest_path": str(manifest_path), "summary": {}, "items": []}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"manifest_path": str(manifest_path), "summary": {}, "items": [], "error": "review_manifest_unreadable"}
    return {
        "manifest_path": str(manifest_path),
        "summary": payload.get("summary", {}),
        "items": payload.get("items", []),
    }


def _make_handler(state: WebAppState):
    static_root = Path(__file__).parent / "web_static"

    class WebHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_file(static_root / "index.html")
                return
            if parsed.path.startswith("/static/"):
                self._send_file(static_root / parsed.path.removeprefix("/static/"))
                return
            if parsed.path == "/api/state":
                self._send_json(build_api_payload(state))
                return
            if parsed.path == "/api/scan":
                query = parse_qs(parsed.query)
                root = Path(query.get("root", [""])[0]).expanduser()
                self._send_json({"products": scan_product_root(root, use_visual_classifier=False), "root": str(root)})
                return
            if parsed.path == "/api/run-state":
                self._send_json(_run_state_payload(state))
                return
            if parsed.path == "/media":
                query = parse_qs(parsed.query)
                path = Path(unquote(query.get("path", [""])[0]))
                self._send_file(path)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/model-create":
                self._create_model_preset()
                return
            if parsed.path == "/api/scene-create":
                self._create_scene_preset()
                return
            payload = self._read_json()
            if parsed.path == "/api/run":
                self._start_run(payload)
                return
            if parsed.path == "/api/audit":
                self._audit_outputs(payload)
                return
            if parsed.path == "/api/review-status":
                self._update_review_status(payload)
                return
            if parsed.path == "/api/review-quality":
                self._update_review_quality(payload)
                return
            if parsed.path == "/api/review-delete":
                self._delete_review_item(payload)
                return
            if parsed.path == "/api/review-delete-all":
                self._delete_all_review_items()
                return
            if parsed.path == "/api/model-delete":
                self._delete_model_preset(payload)
                return
            if parsed.path == "/api/scene-delete":
                self._delete_scene_preset(payload)
                return
            if parsed.path == "/api/prompt-update":
                self._update_prompt(payload)
                return
            if parsed.path == "/api/product-mapping":
                self._save_product_mapping(payload)
                return
            if parsed.path == "/api/build-asset-prompts":
                self._build_asset_prompts()
                return
            if parsed.path == "/api/batch-preflight":
                self._batch_preflight(payload)
                return
            if parsed.path == "/api/export-imagegen-batch":
                self._export_imagegen_batch(payload)
                return
            if parsed.path == "/api/imagegen-batch-status":
                self._imagegen_batch_status(payload)
                return
            if parsed.path == "/api/imagegen-batch-import":
                self._import_imagegen_batch(payload)
                return
            if parsed.path == "/api/delivery-export":
                self._export_delivery(payload)
                return
            if parsed.path == "/api/delivery-validate":
                self._validate_delivery(payload)
                return
            if parsed.path == "/api/export-review-csv":
                self._export_review_csv()
                return
            if parsed.path == "/api/regenerate":
                self._regenerate_review_items(payload)
                return
            if parsed.path == "/api/stop":
                with state.lock:
                    state.run_state.stop_requested = True
                    state.run_state.status = "正在停止，已中断当前 ComfyUI 任务"
                _interrupt_comfyui(state.config.workflow_template_path)
                self._send_json(_run_state_payload(state))
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def _start_run(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            model = str(payload.get("model", ""))
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            if _is_starter_workflow(state.config.workflow_template_path):
                self._send_json(
                    {
                        "ok": False,
                        "error": "当前仍是 starter 工作流，产品图和场景图没有接入生成链路，已禁止正式生成。请先切换到带产品/模特/场景参考控制的 ComfyUI 工作流。",
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return
            production_block = _production_workflow_block_message(state.config.workflow_template_path)
            if production_block:
                self._send_json(
                    {
                        "ok": False,
                        "error": f"正式生成条件未满足：{production_block}",
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return
            with state.lock:
                if state.run_state.running:
                    self._send_json({"ok": False, "error": "已有任务正在运行"}, HTTPStatus.CONFLICT)
                    return
                state.run_state = WebRunState(running=True, status="正在生成", progress_current=0, progress_total=0)

            def worker() -> None:
                try:
                    selection = RenderSelection(model_breed=model, scene_names=scenes, allow_scene_aliases=True)
                    prepared_root = prepare_web_batch_root(
                        batch_root,
                        state.config.log_root.parent / "web_prepared_inputs" / batch_root.name,
                    )
                    summary = state.service.run_batch(
                        state.config,
                        prepared_root,
                        selection=selection,
                        should_stop=lambda: _run_state_payload(state)["stop_requested"],
                    )
                    text = state.service.format_batch_summary(summary)
                    with state.lock:
                        state.run_state.running = False
                        state.run_state.status = "已停止" if state.run_state.stop_requested else "已完成"
                        state.run_state.stop_requested = False
                        state.run_state.progress_current = summary.products_succeeded
                        state.run_state.progress_total = summary.products_total
                        state.run_state.summary = text
                except Exception as exc:  # noqa: BLE001
                    with state.lock:
                        state.run_state.running = False
                        state.run_state.status = "失败"
                        state.run_state.error = str(exc)

            Thread(target=worker, daemon=True).start()
            self._send_json({"ok": True, "run": _run_state_payload(state)})

        def _create_model_preset(self) -> None:
            try:
                fields, files = self._read_form_data()
                preset = state.service.create_model_preset(
                    state.config,
                    model_name=fields.get("modelName", ""),
                    species=fields.get("species", "dog"),
                    breed=fields.get("breed", ""),
                    note=fields.get("note", ""),
                    reference_image=files["front"],
                    back_image=files.get("back"),
                    side_image=files.get("side"),
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "preset": {"id": preset.model_id}, "libraries": scan_asset_libraries(state.config)})

        def _delete_model_preset(self, payload: dict) -> None:
            model_id = str(payload.get("modelId", ""))
            if not model_id:
                self._send_json({"ok": False, "error": "modelId is required"}, HTTPStatus.BAD_REQUEST)
                return
            if not state.service.delete_model_preset(state.config, model_id):
                self._send_json({"ok": False, "error": f"model not found: {model_id}"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "libraries": scan_asset_libraries(state.config)})

        def _create_scene_preset(self) -> None:
            try:
                fields, files = self._read_form_data()
                preset = state.service.create_scene_preset(
                    state.config,
                    scene_name=fields.get("sceneName", ""),
                    category=fields.get("category", ""),
                    note=fields.get("note", ""),
                    image_paths=[files["sceneImage"]],
                    default_model_breed=fields.get("defaultModelBreed", ""),
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "preset": {"id": preset.scene_id}, "libraries": scan_asset_libraries(state.config)})

        def _delete_scene_preset(self, payload: dict) -> None:
            scene_id = str(payload.get("sceneId", ""))
            if not scene_id:
                self._send_json({"ok": False, "error": "sceneId is required"}, HTTPStatus.BAD_REQUEST)
                return
            if not state.service.delete_scene_preset(state.config, scene_id):
                self._send_json({"ok": False, "error": f"scene not found: {scene_id}"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "libraries": scan_asset_libraries(state.config)})

        def _update_prompt(self, payload: dict) -> None:
            kind = str(payload.get("kind", ""))
            asset_id = str(payload.get("id", ""))
            positive_prompt = str(payload.get("positivePrompt", ""))
            negative_prompt = str(payload.get("negativePrompt", ""))
            note = str(payload.get("note", ""))
            if kind not in {"model", "scene"} or not asset_id:
                self._send_json({"ok": False, "error": "kind and id are required"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                if kind == "model":
                    state.service.update_model_prompt(
                        state.config,
                        model_id=asset_id,
                        positive_prompt=positive_prompt,
                        negative_prompt=negative_prompt,
                        note=note,
                    )
                else:
                    state.service.update_scene_prompt(
                        state.config,
                        scene_id=asset_id,
                        positive_prompt=positive_prompt,
                        negative_prompt=negative_prompt,
                        note=note,
                    )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "libraries": scan_asset_libraries(state.config)})

        def _build_asset_prompts(self) -> None:
            result = state.service.build_asset_prompt_libraries(state.config)
            self._send_json(
                {
                    "ok": True,
                    "result": {
                        "models_added": result.models_added,
                        "models_total": result.models_total,
                        "scenes_added": result.scenes_added,
                        "scenes_total": result.scenes_total,
                        "model_library_path": str(result.model_library_path),
                        "scene_library_path": str(result.scene_library_path),
                    },
                    "libraries": scan_asset_libraries(state.config),
                }
            )

        def _save_product_mapping(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            product_name = str(payload.get("productName", ""))
            mapping = payload.get("mapping", {})
            if not product_name or not isinstance(mapping, dict):
                self._send_json({"ok": False, "error": "productName and mapping are required"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                mapping_path = save_product_view_mapping(batch_root, product_name, {str(key): str(value) for key, value in mapping.items()})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "mapping_path": str(mapping_path),
                    "products": scan_product_root(batch_root, use_visual_classifier=False),
                    "root": str(batch_root),
                }
            )

        def _batch_preflight(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            model = str(payload.get("model", ""))
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            try:
                prepared_root = prepare_web_batch_root(
                    batch_root,
                    state.config.log_root.parent / "web_prepared_inputs" / batch_root.name,
                )
                report = state.service.preflight_batch(
                    state.config,
                    prepared_root,
                    selection=RenderSelection(model_breed=model, scene_names=scenes, allow_scene_aliases=True),
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "summary": {
                        "total": report.total,
                        "passed": report.passed,
                        "failed": report.failed,
                        "text": state.service.format_batch_preflight_report(report),
                    },
                }
            )

        def _export_imagegen_batch(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            model = str(payload.get("model", ""))
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            output_root_text = str(payload.get("outputRoot", "")).strip()
            output_root = Path(output_root_text).expanduser() if output_root_text else None
            try:
                prepared_root = prepare_web_batch_root(
                    batch_root,
                    state.config.log_root.parent / "web_prepared_inputs" / batch_root.name,
                )
                package_path = state.service.export_imagegen_batch_job_package(
                    state.config,
                    batch_root=prepared_root,
                    selection=RenderSelection(model_breed=model, scene_names=scenes, allow_scene_aliases=True),
                    output_root=output_root,
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "package_path": str(package_path), "package_url": _media_url(package_path)})

        def _imagegen_batch_status(self, payload: dict) -> None:
            package_path = Path(str(payload.get("packagePath", ""))).expanduser() if payload.get("packagePath") else state.config.log_root / "imagegen_batch_jobs.jsonl"
            try:
                status = state.service.imagegen_batch_status(state.config, package_path)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "status": status})

        def _import_imagegen_batch(self, payload: dict) -> None:
            package_path = Path(str(payload.get("packagePath", ""))).expanduser() if payload.get("packagePath") else state.config.log_root / "imagegen_batch_jobs.jsonl"
            try:
                summary = state.service.import_imagegen_batch_outputs(state.config, package_path)
                status = state.service.imagegen_batch_status(state.config, package_path)
                review = _load_review_payload(state.config)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "summary": summary, "status": status, "review": review})

        def _export_delivery(self, payload: dict) -> None:
            product_name = str(payload.get("productName", ""))
            model_breed = str(payload.get("modelBreed", ""))
            output_root = Path(str(payload.get("outputRoot", ""))).expanduser()
            if not product_name or not model_breed or not str(output_root):
                self._send_json({"ok": False, "error": "productName, modelBreed and outputRoot are required"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                package_root = state.service.export_delivery_package(
                    state.config,
                    product_name=product_name,
                    model_breed=model_breed,
                    output_root=output_root,
                )
                report = state.service.validate_delivery_package(package_root)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "package_root": str(package_root),
                    "report": {
                        "passed": report.passed,
                        "item_count": report.item_count,
                        "file_count": report.file_count,
                        "issues": report.issues,
                        "warnings": report.warnings,
                    },
                }
            )

        def _validate_delivery(self, payload: dict) -> None:
            package_root = Path(str(payload.get("packageRoot", ""))).expanduser()
            report = state.service.validate_delivery_package(package_root)
            self._send_json(
                {
                    "ok": True,
                    "report": {
                        "passed": report.passed,
                        "item_count": report.item_count,
                        "file_count": report.file_count,
                        "issues": report.issues,
                        "warnings": report.warnings,
                    },
                }
            )

        def _audit_outputs(self, payload: dict) -> None:
            min_width = int(payload.get("minWidth", 512))
            min_height = int(payload.get("minHeight", 512))
            view_classifier = None
            if payload.get("auditViewAnchors"):
                from .view_classifier import CLIPViewClassifier

                view_classifier = CLIPViewClassifier()
            report = state.service.audit_outputs(
                state.config,
                min_width=min_width,
                min_height=min_height,
                view_classifier=view_classifier,
            )
            state.service.write_review_manifest(state.config, report)
            self._send_json({"ok": True, "review": _load_review_payload(state.config)})

        def _update_review_status(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            status = str(payload.get("status", ""))
            note = str(payload.get("note", ""))
            if not job_id:
                self._send_json({"ok": False, "error": "jobId is required"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                state.service.update_review_manifest_status(state.config, job_id=job_id, manual_status=status, note=note)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": _load_review_payload(state.config)})

        def _update_review_quality(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            quality_issue = str(payload.get("qualityIssue", ""))
            note = str(payload.get("note", ""))
            if not job_id or not quality_issue:
                self._send_json({"ok": False, "error": "jobId and qualityIssue are required"}, HTTPStatus.BAD_REQUEST)
                return
            review = _load_review_payload(state.config)
            existing = []
            for item in review.get("items", []):
                if str(item.get("job_id", "")) == job_id:
                    existing = [str(issue) for issue in item.get("quality_issues", [])]
                    break
            if quality_issue in existing:
                existing = [issue for issue in existing if issue != quality_issue]
            else:
                existing.append(quality_issue)
            try:
                state.service.update_review_manifest_quality_issues(
                    state.config,
                    job_id=job_id,
                    quality_issues=existing,
                    note=note,
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": _load_review_payload(state.config)})

        def _delete_review_item(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            if not job_id:
                self._send_json({"ok": False, "error": "jobId is required"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                state.service.delete_review_manifest_item(state.config, job_id=job_id)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": _load_review_payload(state.config)})

        def _delete_all_review_items(self) -> None:
            try:
                state.service.delete_all_review_manifest_items(state.config)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": _load_review_payload(state.config)})

        def _export_review_csv(self) -> None:
            try:
                csv_path = state.service.export_review_manifest_csv(state.config)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "csv_path": str(csv_path),
                    "csv_url": _media_url(csv_path),
                    "review": _load_review_payload(state.config),
                }
            )

        def _regenerate_review_items(self, payload: dict) -> None:
            min_width = int(payload.get("minWidth", 512))
            min_height = int(payload.get("minHeight", 512))
            view_classifier = None
            if payload.get("auditViewAnchors"):
                from .view_classifier import CLIPViewClassifier

                view_classifier = CLIPViewClassifier()
            summary = state.service.regenerate_review_items(
                state.config,
                min_width=min_width,
                min_height=min_height,
                include_auto_failed=bool(payload.get("includeAutoFailed")),
                view_classifier=view_classifier,
            )
            self._send_json(
                {
                    "ok": True,
                    "summary": {"total": summary.total, "succeeded": summary.succeeded, "failed": summary.failed},
                    "review": _load_review_payload(state.config),
                }
            )

        def _read_json(self) -> dict:
            length = int(self.headers.get("content-length", "0"))
            if length == 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _read_form_data(self) -> tuple[dict[str, str], dict[str, Path]]:
            upload_root = state.config.log_root / "web_uploads"
            length = int(self.headers.get("content-length", "0"))
            return parse_form_data(self.headers, self.rfile.read(length), upload_root)

        def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return WebHandler
