from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations
import json
import mimetypes
import shutil
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs, quote, unquote, urlparse

from PIL import Image

from .config import load_config
from .models import AppConfig, RenderSelection
from .service import PipelineService


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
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
        "models": _scan_models(config.model_library_path, config.log_root / "model_thumbnail_cache.json"),
        "scenes": _scan_scenes(config.scene_library_path),
    }


def scan_product_root(root: Path, classifier=None) -> list[dict]:
    if not root.exists():
        return []
    products = []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        images = _image_files(child)
        by_stem = {image.stem: image for image in images}
        inferred_views = _infer_raw_views(images)
        has_standard_names = any(key in by_stem for key in REQUIRED_VIEWS)
        visual_views, visual_error = ({}, "")
        if not inferred_views and not has_standard_names and images:
            visual_views, visual_error = _visual_classify_views(images, classifier)
        views = {}
        missing = []
        source_mode = "unknown"
        for key, label in REQUIRED_VIEWS.items():
            image = by_stem.get(key)
            if image is not None:
                source_mode = "standard"
            elif key in inferred_views:
                image = inferred_views[key]
                if source_mode != "standard":
                    source_mode = "inferred_raw"
            elif key in visual_views:
                image = visual_views[key]
                if source_mode not in {"standard", "inferred_raw"}:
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
                "source_mode": "visual_failed" if visual_error and missing else source_mode,
                "recognition_error": visual_error,
                "views": views,
            }
        )
    return products


def prepare_web_batch_root(raw_root: Path, prepared_root: Path, classifier=None) -> Path:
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
    return {
        "config": {
            "model_library_path": str(state.config.model_library_path),
            "scene_library_path": str(state.config.scene_library_path),
            "output_root": str(state.config.output_root),
            "workflow_template_path": str(state.config.workflow_template_path),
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


def _scan_models(root: Path, cache_path: Path | None = None) -> list[dict[str, str]]:
    if not root.exists():
        return []
    cache = _read_thumbnail_cache(cache_path)
    updated_cache = dict(cache)
    items = []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        image = _cached_model_thumbnail(child, cache) or select_model_thumbnail(child)
        if image is None:
            continue
        updated_cache[child.name] = {"signature": _image_signature(child), "thumbnail": str(image)}
        items.append({"name": child.name, "thumbnail": _media_url(image), "path": str(child)})
    if cache_path is not None and updated_cache != cache:
        _write_thumbnail_cache(cache_path, updated_cache)
    return items


def _scan_scenes(root: Path) -> list[dict[str, str]]:
    if not root.exists():
        return []
    items = []
    for image in _image_files(root):
        name = image.parent.name if image.stem.startswith("background") and image.parent != root else image.stem
        items.append({"name": name, "thumbnail": _media_url(image), "path": str(image)})
    return sorted(items, key=lambda item: item["name"])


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
                self._send_json({"products": scan_product_root(root), "root": str(root)})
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
            if parsed.path == "/api/regenerate":
                self._regenerate_review_items(payload)
                return
            if parsed.path == "/api/stop":
                with state.lock:
                    state.run_state.stop_requested = True
                    state.run_state.status = "已请求停止，当前图片完成后停止"
                self._send_json(_run_state_payload(state))
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def _start_run(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            model = str(payload.get("model", ""))
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            with state.lock:
                if state.run_state.running:
                    self._send_json({"ok": False, "error": "已有任务正在运行"}, HTTPStatus.CONFLICT)
                    return
                state.run_state = WebRunState(running=True, status="正在生成", progress_current=0, progress_total=0)

            def worker() -> None:
                try:
                    selection = RenderSelection(model_breed=model, scene_names=scenes)
                    prepared_root = prepare_web_batch_root(
                        batch_root,
                        state.config.log_root.parent / "web_prepared_inputs" / batch_root.name,
                    )
                    summary = state.service.run_batch(state.config, prepared_root, selection=selection)
                    text = state.service.format_batch_summary(summary)
                    with state.lock:
                        state.run_state.running = False
                        state.run_state.status = "已完成"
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

        def _regenerate_review_items(self, payload: dict) -> None:
            min_width = int(payload.get("minWidth", 512))
            min_height = int(payload.get("minHeight", 512))
            summary = state.service.regenerate_review_items(
                state.config,
                min_width=min_width,
                min_height=min_height,
                include_auto_failed=bool(payload.get("includeAutoFailed")),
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
