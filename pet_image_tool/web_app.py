from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.parser import BytesParser
from email.policy import default
from itertools import permutations
import csv
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread, local
from typing import Callable, Mapping
from urllib.parse import parse_qs, quote, unquote, urlparse

from itsdangerous import BadSignature, URLSafeSerializer
from PIL import Image
from .list_preview import send_list_preview

from .openai_image import DEFAULT_OPENAI_IMAGE_MODEL, DEFAULT_OPENAI_BASE_URL, OPENAI_IMAGE_ENDPOINT, _provider_urlopen, normalize_openai_base_url, openai_images_endpoint, validate_openai_api_key
from .asset_registry import AssetRegistry
from .config import load_config
from .model_presets import (
    MODEL_REAL_PHOTO_NEGATIVE_PROMPT,
    MODEL_REAL_PHOTO_PROMPT,
    MODEL_REAL_PHOTO_STYLE_CONSTRAINTS,
    ModelPresetStore,
)
from .hard_light_scenes import ensure_solid_hard_light_scene_presets
from .models import AppConfig, RenderSelection
from .platform.accounts import AccountService
from .platform.auth import (
    create_session as create_platform_session,
    delete_session as delete_platform_session,
    load_session_user as load_platform_session_user,
    verify_password as verify_platform_password,
)
from .platform.billing import BillingService
from .platform.db import apply_schema, open_connection as open_platform_connection
from .platform.plans import PlanService
from .platform.reporting import ReportingService
from .prompt_v6 import normalize_prompt_version, prompt_version_label
from .review_trash import (
    REVIEW_TRASH_RETENTION_HOURS,
    get_review_trash_entry,
    list_review_trash_entries,
    move_review_item_to_trash,
    purge_expired_review_trash,
    restore_review_trash_entry,
)
from .selling_points import (
    DEFAULT_ARK_IMAGE_MODEL as SP_DEFAULT_ARK_IMAGE_MODEL,
    SELLING_POINT_ASPECT_RATIOS,
    SELLING_POINT_LANGUAGES,
    SELLING_POINT_STYLE_PRESETS,
    build_selling_point_zip_bytes,
    delete_selling_point_task,
    generate_selling_point_task,
    list_selling_point_tasks,
    normalize_aspect_ratio as normalize_sp_aspect_ratio,
    normalize_language_codes as normalize_sp_languages,
    normalize_render_mode as normalize_sp_render_mode,
    normalize_style_id as normalize_sp_style_id,
    parse_chinese_selling_points,
    read_selling_point_billing_events,
    resolve_deepseek_config,
    resolve_selling_point_file,
    translate_selling_points,
)
from .scene_presets import ScenePresetStore
from .scene_access import (
    can_permanently_delete_scene,
    can_view_scene,
    decorate_visible_scenes,
    remove_scene_access,
    scene_entry,
)
from .service import PipelineService
from .workflow_requirements import production_requirement_issues


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
PRODUCT_MAPPING_FILENAME = ".pet_image_mapping.json"
REQUIRED_VIEWS = {
    "model_front": "真狗正面",
    "model_side": "真狗侧面",
    "model_back": "真狗背面",
}
OUTPUT_VIEW_LABELS = {
    "front": "正面",
    "side": "侧面",
    "back": "背面",
}
DAILY_STARTUP_CACHE_FILES = (
    "imagegen_batch_jobs.jsonl",
    "imagegen_jobs.jsonl",
    "model_thumbnail_cache.json",
)
DAILY_STARTUP_MARKER = ".web_ui_daily_cleanup_date"
WEB_UI_PREFERENCES_FILENAME = "web_ui_preferences.json"
LOGIN_FAILURE_LIMIT = 5
LOGIN_LOCK_SECONDS = 10 * 60
OPERATOR_ACCOUNT_ADMIN_ROLES = {"admin", "administrator", "管理员"}
TEMPORARY_FILE_RETENTION_DAYS = 7
IMAGEGEN_ACCOUNT_QUOTA_LIMIT = 50
IMAGEGEN_RETENTION_DAYS = 7
REVIEW_ASSET_EVENTS_FILENAME = "review_asset_events.jsonl"
CONSUMPTION_SETTINGS_FILENAME = "consumption_settings.json"
DEFAULT_IMAGE_UNIT_PRICE_CENTS = 22
OPENAI_IMAGE2_UNIT_PRICE_CENTS = 15
SEEDREAM_50_UNIT_PRICE_CENTS = 22
SEEDREAM_55_INPUT_CENTS = 5
SEEDREAM_55_OUTPUT_TIER1_CENTS = 13  # <= 2.61M px
SEEDREAM_55_OUTPUT_TIER2_CENTS = 23  # 2.61M < px <= 4.63M (e.g. 2048x2048)
SEEDREAM_55_OUTPUT_TIER3_CENTS = 52  # > 4.63M px


def _model_contract_discount(provider: str = "", model: str = "") -> tuple[float, str]:
    """Signed Volcengine contract discounts: Seedream 5.5 = 9折 (2026-12-08), Seedream 5.0 = 8折 (2026-11-02), OpenAI = 原价."""
    norm_provider = str(provider or "").strip().lower()
    norm_model = str(model or "").strip().lower()
    if norm_provider in {"openai", "openai_official"} or "gpt-image" in norm_model or "openai" in norm_model:
        return 1.0, ""
    if "seedream-5-5" in norm_model or "seedream 5.5" in norm_model or norm_model == "doubao-seedream-5-5-261028":
        return 0.90, "9折"
    if "seedream-5-0" in norm_model or "seedream 5.0" in norm_model or norm_model == "doubao-seedream-5-0-260128":
        return 0.80, "8折"
    return 1.0, ""


def _parse_pixel_count(size_text: object, width: object = None, height: object = None) -> int:
    try:
        w, h = int(width or 0), int(height or 0)
        if w > 0 and h > 0:
            return w * h
    except (TypeError, ValueError):
        pass
    text = str(size_text or "").strip().lower()
    if "x" in text:
        parts = text.split("x", 1)
        try:
            w, h = int(parts[0].strip()), int(parts[1].strip())
            if w > 0 and h > 0:
                return w * h
        except (TypeError, ValueError):
            pass
    # Default AI Image System output size is 2048x2048 (4,194,304 px)
    return 2048 * 2048


def _estimate_model_unit_price_cents(
    *,
    provider: str = "",
    model: str = "",
    input_images: int = 1,
    output_size: object = "",
    output_width: object = None,
    output_height: object = None,
    fallback_cents: int = DEFAULT_IMAGE_UNIT_PRICE_CENTS,
) -> int:
    """Estimate per-output-image cost in CNY cents by actual model, output pixel tier, and reference image count."""
    norm_provider = str(provider or "").strip().lower()
    norm_model = str(model or "").strip().lower()
    if norm_provider in {"openai", "openai_official"} or "gpt-image" in norm_model or "openai" in norm_model:
        return OPENAI_IMAGE2_UNIT_PRICE_CENTS
    if "seedream-5-5" in norm_model or "seedream 5.5" in norm_model or norm_model == "doubao-seedream-5-5-261028":
        ref_count = max(int(input_images or 0), 0)
        px = _parse_pixel_count(output_size, output_width, output_height)
        if px <= 2_610_000:
            out_cents = SEEDREAM_55_OUTPUT_TIER1_CENTS
        elif px <= 4_630_000:
            out_cents = SEEDREAM_55_OUTPUT_TIER2_CENTS
        else:
            out_cents = SEEDREAM_55_OUTPUT_TIER3_CENTS
        return ref_count * SEEDREAM_55_INPUT_CENTS + out_cents
    if "seedream-5-0" in norm_model or "seedream 5.0" in norm_model or norm_model == "doubao-seedream-5-0-260128":
        return SEEDREAM_50_UNIT_PRICE_CENTS
    return int(fallback_cents or DEFAULT_IMAGE_UNIT_PRICE_CENTS)
DEFAULT_DAILY_WARNING_CENTS = 30000
ACCOUNT_DISPLAY_NAMES = {"小琴": "小王"}
ACCOUNT_ENDPOINTS = {
    "胡娟": "ep-20260716151539-fh5tx",
    "洁琳": "ep-20260716151622-mpwjm",
    "小琴": "ep-20260716151638-pstqd",
    "小王": "ep-20260716151638-pstqd",
    "leven": "ep-20260716152553-fqnmn",
    "张成": "ep-20260716152722-rqzdq",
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
    platform_store: object | None = None
    service: PipelineService = field(default_factory=PipelineService)
    run_state: WebRunState = field(default_factory=WebRunState)
    lock: Lock = field(default_factory=Lock)
    ark_running_packages: set[str] = field(default_factory=set)
    ark_cancel_requested: set[str] = field(default_factory=set)
    login_failures: dict[str, dict[str, int | float]] = field(default_factory=dict)
    imagegen_task_cache: list[dict] = field(default_factory=list)
    imagegen_task_cache_at: float = 0.0
    imagegen_task_cache_lock: Lock = field(default_factory=Lock)
    generation_submit_lock: Lock = field(default_factory=Lock)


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


def _append_model_prompt_fragment(base: str, fragment: str) -> str:
    base = base.strip()
    fragment = fragment.strip()
    if not fragment:
        return base
    if fragment in base:
        return base
    if not base:
        return fragment
    return f"{base}；{fragment}"


def _model_prompt_for_display(prompt: str) -> str:
    return _append_model_prompt_fragment(prompt, MODEL_REAL_PHOTO_PROMPT)


def _model_negative_for_display(negative_prompt: str) -> str:
    return _append_model_prompt_fragment(negative_prompt, MODEL_REAL_PHOTO_NEGATIVE_PROMPT)


def _model_note_for_display(note: str) -> str:
    return _append_model_prompt_fragment(note, MODEL_REAL_PHOTO_STYLE_CONSTRAINTS)


def scan_product_root(
    root: Path,
    classifier=None,
    use_visual_classifier: bool = True,
    visual_overrides_existing: bool = False,
    visual_target_products: set[str] | None = None,
    use_subject_pair_classifier: bool = False,
) -> list[dict]:
    if not root.exists():
        return []
    products = []
    active_classifier = classifier
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir() or _is_hidden_storage_path(child.relative_to(root)):
            continue
        images = _image_files(child)
        by_stem = {image.stem: image for image in images}
        manual_views = _manual_mapped_views(child, images)
        subject_named_views = _infer_subject_named_views(images)
        inferred_views, inferred_source_mode, inferred_error = _infer_raw_views(
            images,
            classifier=active_classifier,
            use_subject_pair_classifier=use_subject_pair_classifier and not manual_views and not subject_named_views,
        )
        has_standard_names = any(key in by_stem for key in REQUIRED_VIEWS)
        visual_views, visual_error = ({}, "")
        if inferred_error:
            visual_error = inferred_error
        product_is_visual_target = visual_target_products is None or child.name in visual_target_products
        should_use_visual = images and use_visual_classifier and product_is_visual_target and (
            visual_overrides_existing or (not inferred_views and not has_standard_names)
        )
        if should_use_visual:
            if active_classifier is None:
                try:
                    active_classifier = _default_visual_classifier()
                except Exception as exc:  # noqa: BLE001
                    visual_error = f"视觉识别失败: {exc}"
                else:
                    visual_views, visual_error = _visual_classify_views(images, active_classifier)
            else:
                visual_views, visual_error = _visual_classify_views(images, active_classifier)
        elif not inferred_views and not has_standard_names and images:
            visual_error = "未按标准命名，已跳过视觉识别以保持页面响应"
        views = {}
        missing = []
        source_mode = "unknown"
        for key, label in REQUIRED_VIEWS.items():
            image = visual_views.get(key) if visual_overrides_existing else None
            if image is not None:
                source_mode = "visual_ai"
            elif manual_views.get(key) is not None:
                image = manual_views[key]
                source_mode = "manual_mapping"
            elif subject_named_views.get(key) is not None:
                image = subject_named_views[key]
                if source_mode != "manual_mapping":
                    source_mode = "manual_subject_names"
            elif key in by_stem:
                image = by_stem[key]
                if source_mode != "manual_mapping":
                    source_mode = "standard"
            elif key in inferred_views:
                image = inferred_views[key]
                if source_mode not in {"manual_mapping", "standard"}:
                    source_mode = inferred_source_mode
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
                "source_mode": "visual_failed_fallback"
                if visual_error and product_is_visual_target and use_visual_classifier and not missing
                else "visual_failed"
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


def prepare_web_batch_root(
    raw_root: Path,
    prepared_root: Path,
    classifier=None,
    selected_products: list[str] | None = None,
    use_visual_classifier: bool = False,
    visual_overrides_existing: bool = False,
    visual_target_products: set[str] | None = None,
    use_subject_pair_classifier: bool = False,
) -> Path:
    selected = {name for name in selected_products or [] if name}
    prepared_root.mkdir(parents=True, exist_ok=True)
    for product in scan_product_root(
        raw_root,
        classifier=classifier,
        use_visual_classifier=use_visual_classifier and not visual_overrides_existing,
        visual_overrides_existing=False,
        visual_target_products=visual_target_products,
        use_subject_pair_classifier=use_subject_pair_classifier,
    ):
        if selected and product["name"] not in selected:
            continue
        if not product["complete"]:
            continue
        target = prepared_root / product["name"]
        target.mkdir(parents=True, exist_ok=True)
        for key in REQUIRED_VIEWS:
            source = Path(product["views"][key]["path"])
            destination = target / f"{key}.png"
            _copy_as_png(source, destination)
    return prepared_root


def _scan_products_for_api(query: dict[str, list[str]], classifier=None, config: AppConfig | None = None) -> dict:
    root = Path(query.get("root", [""])[0]).expanduser()
    if config is not None and str(root).strip():
        _save_web_ui_preferences(config, {"product_root": str(root)})
    target_names = {
        name.strip()
        for raw in query.get("products", [])
        for name in raw.split(",")
        if name.strip()
    }
    return {
        "products": scan_product_root(
            root,
            classifier=classifier,
            use_visual_classifier=False,
            visual_overrides_existing=False,
            visual_target_products=target_names if target_names else None,
            use_subject_pair_classifier=False,
        ),
        "root": str(root),
        "visual": False,
        "visual_targets": sorted(target_names),
    }


def build_api_payload(state: WebAppState, *, include_history: bool = True) -> dict:
    return {
        "config": {
            "model_library_path": str(state.config.model_library_path),
            "scene_library_path": str(state.config.scene_library_path),
            "output_root": str(state.config.output_root),
        },
        "workflow_readiness": {
            "ready": True,
            "issues": [],
        },
        "ark_readiness": _ark_readiness_payload(state),
        "libraries": scan_asset_libraries(state.config),
        "run": _run_state_payload(state),
        "review": _load_review_payload(state.config) if include_history else {},
        "imagegen_tasks": _imagegen_task_records(state) if include_history else [],
        "preferences": _load_web_ui_preferences(state.config),
    }


def _ark_readiness_payload(state: WebAppState | None = None) -> dict:
    api_key = _current_ark_api_key(state)
    ready = bool(api_key.strip())
    return {
        "ready": ready,
        "api_key": api_key,
        "masked_api_key": _mask_secret(api_key),
        "status": "saved" if ready else "missing",
        "message": "出图密钥已保存" if ready else "出图密钥未配置",
    }


def _public_ark_readiness_payload(payload: Mapping[str, object]) -> dict:
    public_payload = dict(payload)
    public_payload.pop("api_key", None)
    public_payload.pop("masked_api_key", None)
    return public_payload


def _current_ark_api_key(state: WebAppState | None = None) -> str:
    env_key = os.environ.get("ARK_API_KEY", "").strip()
    if env_key:
        return env_key
    if state is None or state.config_path is None:
        return ""
    env_path = _ark_env_path(state)
    values = _read_env_values(env_path)
    return values.get("ARK_API_KEY", "").strip()


def _mask_secret(value: str) -> str:
    text = value.strip()
    if len(text) <= 8:
        return text
    if len(text) <= 14:
        return f"{text[:4]}...{text[-4:]}"
    return f"{text[:8]}...{text[-6:]}"


def _empty_account_ark_key_binding() -> dict:
    return {
        "bound": False,
        "masked_api_key": "",
        "split_item_id": "",
        "note": "",
        "updated_at": "",
    }


def _public_account_ark_key_binding(row: Mapping[str, object] | None) -> dict:
    if not row:
        return _empty_account_ark_key_binding()
    api_key = str(row.get("api_key", "")).strip()
    updated_at = row.get("updated_at") or ""
    if hasattr(updated_at, "isoformat"):
        updated_at = updated_at.isoformat()
    return {
        "bound": bool(api_key),
        "masked_api_key": _mask_secret(api_key) if api_key else "",
        "split_item_id": str(row.get("split_item_id", "") or "").strip(),
        "note": str(row.get("note", "") or "").strip(),
        "updated_at": str(updated_at),
    }


def _local_account_ark_keys(store) -> dict[int, dict]:
    keys = store.setdefault("account_ark_keys", {})
    normalized: dict[int, dict] = {}
    changed = False
    for raw_user_id, binding in list(keys.items()):
        if not isinstance(binding, dict):
            changed = True
            continue
        try:
            user_id = int(raw_user_id)
        except (TypeError, ValueError):
            changed = True
            continue
        normalized[user_id] = binding
        if raw_user_id != user_id:
            changed = True
    if changed:
        store["account_ark_keys"] = normalized
    return store["account_ark_keys"]


def _account_ark_key_row(state: WebAppState, user_id: int) -> dict | None:
    store = _platform_store(state)
    if hasattr(store, "execute"):
        row = store.execute(
            """
            SELECT api_key, split_item_id, note, updated_at
            FROM account_ark_keys
            WHERE user_id = %s
            """,
            (int(user_id),),
        ).fetchone()
        _rollback_platform_store(store)
        return dict(row) if row else None
    return _local_account_ark_keys(store).get(int(user_id))


def _account_ark_api_key(state: WebAppState, user: Mapping[str, object] | None) -> str:
    if user is None:
        return _current_ark_api_key(state)
    try:
        user_id = int(user.get("id"))
    except (TypeError, ValueError):
        return ""
    row = _account_ark_key_row(state, user_id)
    return str(row.get("api_key", "")).strip() if row else ""


def _account_ark_endpoint_id(state: WebAppState, user: Mapping[str, object] | None) -> str:
    if user is None:
        return ""
    try:
        user_id = int(user.get("id"))
    except (TypeError, ValueError):
        return ""
    row = _account_ark_key_row(state, user_id)
    configured = str(row.get("split_item_id", "")).strip() if row else ""
    if configured.startswith("ep-"):
        return configured
    return ACCOUNT_ENDPOINTS.get(str(user.get("username", "")).strip(), "")



def _image_provider(value: object) -> str:
    provider = str(value or "ark").strip()
    if provider not in {"ark", "openai", "openai_official"}:
        raise ValueError("请选择有效的模型服务商。")
    return provider


SEEDREAM_55_MODEL = "doubao-seedream-5-5-261028"
ARK_MODEL_CHOICES = {"account": "豆包-seedream5.0", SEEDREAM_55_MODEL: "豆包-seedream5.5"}


def _ark_model_choice(value: object) -> str:
    choice = str(value or "account").strip()
    # Older clients sent this display default while the server used the account endpoint.
    if choice in {"doubao-seedream-5-0-260128", "openai:gpt-image-2"}:
        return "account"
    if choice not in ARK_MODEL_CHOICES:
        raise ValueError("请选择有效的生图模型。")
    return choice


def _resolve_generation_model(provider: str, choice: object, account_endpoint: str) -> str:
    if provider in {"openai", "openai_official"}:
        return DEFAULT_OPENAI_IMAGE_MODEL
    selected = _ark_model_choice(choice)
    return SEEDREAM_55_MODEL if selected == SEEDREAM_55_MODEL else "doubao-seedream-5-0-260128"


def _account_image_key_row(state: WebAppState, user_id: int, provider: str) -> dict | None:
    provider = _image_provider(provider)
    if provider == "ark":
        return _account_ark_key_row(state, user_id)
    store = _platform_store(state)
    if hasattr(store, "execute"):
        row = store.execute("SELECT api_key, base_url, note, updated_at FROM account_image_keys WHERE user_id = %s AND provider = %s", (int(user_id), provider)).fetchone()
        _rollback_platform_store(store)
        return dict(row) if row else None
    return store.setdefault("account_image_keys", {}).get((int(user_id), provider))


def _account_image_provider_config(state: WebAppState, user: Mapping[str, object]) -> dict:
    providers = {}
    for provider, label, model in [("ark", "豆包", "doubao-seedream-5-0-260128"), ("openai", "OpenAI", DEFAULT_OPENAI_IMAGE_MODEL), ("openai_official", "OpenAI 官方", DEFAULT_OPENAI_IMAGE_MODEL)]:
        row = _account_image_key_row(state, int(user["id"]), provider)
        providers[provider] = {**_public_account_ark_key_binding(row), "label": label, "model": model}
        if provider in {"openai", "openai_official"}:
            providers[provider]["base_url"] = DEFAULT_OPENAI_BASE_URL if provider == "openai_official" else normalize_openai_base_url(str((row or {}).get("base_url") or DEFAULT_OPENAI_BASE_URL))
    preferences = _load_account_web_ui_preferences(state.config, user)
    selected = preferences.get("image_provider", "ark")
    if selected == "openai_official":
        selected = "openai"
    selected_model = preferences.get("image_model", "account")
    return {"selected_provider": selected if selected in providers else "ark", "providers": providers,
            "selected_model": selected_model if selected_model in ARK_MODEL_CHOICES else "account",
            "ark_models": [{"id": key, "label": label} for key, label in ARK_MODEL_CHOICES.items()]}

def _consumption_settings(state: WebAppState) -> dict:
    path = state.config.log_root / CONSUMPTION_SETTINGS_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        payload = {}
    warning_lines = payload.get("daily_warning_cents") if isinstance(payload.get("daily_warning_cents"), dict) else {}
    return {"daily_warning_cents": {str(key): max(int(value), 1) for key, value in warning_lines.items()}}


def _save_consumption_warning_line(state: WebAppState, user_id: int, amount_cents: int) -> dict:
    settings = _consumption_settings(state)
    settings["daily_warning_cents"][str(int(user_id))] = max(int(amount_cents), 1)
    _write_json_file_atomic(state.config.log_root / CONSUMPTION_SETTINGS_FILENAME, settings)
    return settings


def _display_account_name(value: object) -> str:
    name = str(value or "").strip()
    return ACCOUNT_DISPLAY_NAMES.get(name, name)


def _account_ark_readiness_payload(state: WebAppState, user: Mapping[str, object] | None) -> dict:
    if user is None:
        return _ark_readiness_payload(state)
    row = _account_ark_key_row(state, int(user["id"]))
    binding = _public_account_ark_key_binding(row)
    return {
        "ready": binding["bound"],
        "masked_api_key": binding["masked_api_key"],
        "status": "saved" if binding["bound"] else "missing",
        "message": "当前账号出图 Key 已绑定" if binding["bound"] else "当前账号尚未配置所选服务商的密钥，请先配置。",
        "account_binding": binding,
    }


def _ark_env_path(state: WebAppState) -> Path:
    if state.config_path is not None:
        return state.config_path.parent / ".env.local"
    return Path("config") / ".env.local"


def _read_env_values(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def _write_env_value(path: Path, key: str, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines() if path.exists() else []
    next_lines: list[str] = []
    replaced = False
    for raw_line in lines:
        stripped = raw_line.strip()
        candidate = stripped[len("export ") :].strip() if stripped.startswith("export ") else stripped
        if candidate.startswith(f"{key}="):
            next_lines.append(f"{key}={value}")
            replaced = True
        else:
            next_lines.append(raw_line)
    if not replaced:
        next_lines.append(f"{key}={value}")
    path.write_text("\n".join(next_lines).rstrip() + "\n", encoding="utf-8")


def _is_official_ark_endpoint(url_text: str) -> bool:
    try:
        parsed = urlparse(str(url_text or "").strip())
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    return host == "ark.cn-beijing.volces.com" or host.endswith(".volces.com") or host.endswith(".volcengineapi.com")


def _validate_ark_api_key(api_key: str, endpoint: str = "https://ark.cn-beijing.volces.com/api/v3/images/generations") -> dict:
    key = api_key.strip()
    if not key:
        return {"ok": False, "status": "missing", "message": "请先填写出图密钥。"}
    if len(key) < 12:
        return {"ok": False, "status": "invalid_format", "message": "密钥长度过短，请检查是否复制完整。"}
    if not _is_official_ark_endpoint(endpoint):
        return {"ok": False, "status": "invalid_endpoint", "message": "出图接口地址仅支持官方火山方舟 HTTPS 域名。"}
    models_endpoint = endpoint.replace("/images/generations", "/models")
    if not _is_official_ark_endpoint(models_endpoint):
        return {"ok": False, "status": "invalid_endpoint", "message": "出图接口地址仅支持官方火山方舟 HTTPS 域名。"}
    request = urllib.request.Request(
        models_endpoint,
        headers={"authorization": f"Bearer {key}", "accept": "application/json"},
        method="GET",
    )
    try:
        with _provider_urlopen(request, timeout=8) as response:
            if 200 <= response.status < 300:
                return {"ok": True, "status": "verified", "message": "密钥校验通过，可以出图。"}
            return {"ok": False, "status": "remote_error", "message": f"校验异常：服务返回 {response.status}。"}
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return {"ok": False, "status": "invalid_key", "message": "密钥不可用，请检查是否填错或权限不足。"}
        return {"ok": False, "status": "remote_error", "message": f"校验异常：服务返回 {exc.code}。"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "network_error", "message": f"校验失败：{exc}"}


def _web_ui_preferences_path(config: AppConfig) -> Path:
    return config.log_root / WEB_UI_PREFERENCES_FILENAME


def _load_all_web_ui_preferences(config: AppConfig) -> dict:
    path = _web_ui_preferences_path(config)
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(payload, dict):
        return {}
    return payload


def _clean_web_ui_preferences(payload: dict) -> dict[str, str]:
    return {str(key): str(value) for key, value in payload.items() if str(value).strip()}


def _load_web_ui_preferences(config: AppConfig) -> dict[str, str]:
    payload = _load_all_web_ui_preferences(config)
    return _clean_web_ui_preferences({key: value for key, value in payload.items() if not isinstance(value, (dict, list))})


def _account_web_ui_preferences_key(user: dict | None) -> str:
    if user is None:
        return ""
    try:
        return str(int(user["id"]))
    except (KeyError, TypeError, ValueError):
        return ""


def _load_account_web_ui_preferences(config: AppConfig, user: dict | None) -> dict[str, str]:
    preferences = _load_web_ui_preferences(config)
    user_key = _account_web_ui_preferences_key(user)
    if not user_key:
        return preferences
    payload = _load_all_web_ui_preferences(config)
    users = payload.get("users")
    if not isinstance(users, dict):
        return _default_account_web_ui_preferences(config, user)
    user_preferences = users.get(user_key)
    if not isinstance(user_preferences, dict):
        return _default_account_web_ui_preferences(config, user)
    cleaned = _clean_web_ui_preferences(user_preferences)
    return cleaned or _default_account_web_ui_preferences(config, user)


def _default_account_web_ui_preferences(config: AppConfig, user: dict | None) -> dict[str, str]:
    if user is None:
        return _load_web_ui_preferences(config)
    upload_root = _account_product_upload_root(config, user)
    if upload_root.exists() and any(_image_files(upload_root)):
        return {"product_root": str(upload_root)}
    return {}


def _effective_account_web_ui_preferences(config: AppConfig, user: dict | None) -> dict[str, str]:
    account_preferences = _load_account_web_ui_preferences(config, user)
    return account_preferences or _load_web_ui_preferences(config)


_WEB_UI_PREFS_LOCK = Lock()
_REVIEW_FALLBACK_LOCK = Lock()


def _save_account_web_ui_preferences(config: AppConfig, user: dict | None, updates: dict[str, str]) -> dict[str, str]:
    user_key = _account_web_ui_preferences_key(user)
    if not user_key:
        return _save_web_ui_preferences(config, updates)
    with _WEB_UI_PREFS_LOCK:
        payload = _load_all_web_ui_preferences(config)
        users = payload.get("users")
        if not isinstance(users, dict):
            users = {}
        preferences = _clean_web_ui_preferences(users.get(user_key, {}) if isinstance(users.get(user_key), dict) else {})
        for key, value in updates.items():
            text = str(value).strip()
            if text:
                preferences[str(key)] = text
            else:
                preferences.pop(str(key), None)
        users[user_key] = preferences
        payload["users"] = users
        path = _web_ui_preferences_path(config)
        _write_json_file_atomic(path, payload)
        return preferences


def _load_local_price_settings(config: AppConfig) -> dict[int, int]:
    payload = _load_all_web_ui_preferences(config)
    prices = payload.get("local_price_cents_by_admin")
    if not isinstance(prices, dict):
        return {}
    result: dict[int, int] = {}
    for key, value in prices.items():
        try:
            admin_id = int(key)
            price_cents = int(value)
        except (TypeError, ValueError):
            continue
        if admin_id > 0 and price_cents > 0:
            result[admin_id] = price_cents
    return result


def _apply_local_price_settings(config: AppConfig, store) -> None:
    if hasattr(store, "execute") or not hasattr(store, "balances"):
        return
    prices = _load_local_price_settings(config)
    if not prices:
        return
    store.price_cents_by_admin = dict(prices)
    first_price = next(iter(prices.values()), 0)
    if first_price > 0:
        store.price_cents = first_price


def _save_local_price_setting(config: AppConfig, admin_user_id: int, image_price_cents: int) -> None:
    with _WEB_UI_PREFS_LOCK:
        payload = _load_all_web_ui_preferences(config)
        prices = payload.get("local_price_cents_by_admin")
        if not isinstance(prices, dict):
            prices = {}
        prices[str(int(admin_user_id))] = int(image_price_cents)
        payload["local_price_cents_by_admin"] = prices
        path = _web_ui_preferences_path(config)
        _write_json_file_atomic(path, payload)


def _save_web_ui_preferences(config: AppConfig, updates: dict[str, str]) -> dict[str, str]:
    with _WEB_UI_PREFS_LOCK:
        payload = _load_all_web_ui_preferences(config)
        for key, value in updates.items():
            text = str(value).strip()
            if text:
                payload[str(key)] = text
            else:
                payload.pop(str(key), None)
        path = _web_ui_preferences_path(config)
        _write_json_file_atomic(path, payload)
        return _clean_web_ui_preferences({key: value for key, value in payload.items() if not isinstance(value, (dict, list))})


def _imagegen_task_dir(config: AppConfig) -> Path:
    return config.log_root / "imagegen_tasks"


def _daily_startup_cache_cleanup(log_root: Path) -> None:
    log_root.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    marker_path = log_root / DAILY_STARTUP_MARKER
    if marker_path.exists() and marker_path.read_text(encoding="utf-8").strip() == today:
        return

    for filename in DAILY_STARTUP_CACHE_FILES:
        path = log_root / filename
        if path.exists() and path.is_file():
            path.unlink()

    purge_expired_review_trash(log_root)
    marker_path.write_text(today, encoding="utf-8")


def _safe_storage_segment(value: object, fallback: str = "unknown") -> str:
    text = str(value or "").strip() or fallback
    text = re.sub(r"[\\/:*?\"<>|]+", "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text or fallback


def _user_id_text(user: dict | None) -> str:
    if user is None:
        return "unknown"
    try:
        return str(int(user["id"]))
    except (KeyError, TypeError, ValueError):
        return "unknown"


def _username_text(user: dict | None) -> str:
    return str((user or {}).get("username") or (user or {}).get("user") or "unknown").strip() or "unknown"


def _temporary_storage_root(config: AppConfig) -> Path:
    return config.output_root.parent / "temporary_storage"


def _product_uploads_root(config: AppConfig) -> Path:
    return _temporary_storage_root(config) / "product_uploads"


def _account_product_upload_root(config: AppConfig, user: dict) -> Path:
    return _product_uploads_root(config) / f"{_safe_storage_segment(_user_id_text(user))}-{_safe_storage_segment(_username_text(user))}"


def _account_output_base_root(config: AppConfig) -> Path:
    return config.output_root


def _account_output_root(config: AppConfig, user: dict, task_id: str) -> Path:
    return _account_output_base_root(config) / f"{_safe_storage_segment(_user_id_text(user))}-{_safe_storage_segment(_username_text(user))}" / _safe_storage_segment(task_id)


def _is_hidden_storage_path(path: Path) -> bool:
    return any(part.startswith(".") or part.startswith("._") for part in path.parts)


def _remove_empty_parents(path: Path, stop_at: Path) -> int:
    deleted = 0
    current = path
    stop_at = stop_at.resolve()
    while current.exists() and current.is_dir():
        try:
            if os.path.commonpath([str(current.resolve()), str(stop_at)]) != str(stop_at):
                break
        except Exception:  # noqa: BLE001
            break
        if current.resolve() == stop_at:
            break
        try:
            current.rmdir()
        except OSError:
            break
        deleted += 1
        current = current.parent
    return deleted


def _protected_review_trash_targets(log_root: Path, *, now_ts: float | None = None) -> tuple[set[str], list[Path]]:
    current_ts = time.time() if now_ts is None else float(now_ts)
    protected_task_ids: set[str] = set()
    protected_output_paths: list[Path] = []
    for entry in list_review_trash_entries(log_root, purge=False):
        try:
            expires_ts = float(entry.get("expires_ts", 0) or 0)
        except (TypeError, ValueError):
            expires_ts = 0.0
        trash_path_text = str(entry.get("trash_path", "")).strip()
        trash_exists = bool(trash_path_text and Path(trash_path_text).expanduser().is_file())
        if expires_ts <= current_ts and not trash_exists:
            continue
        item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
        for candidate in (entry.get("task_id"), item.get("task_id"), item.get("product_name")):
            text = str(candidate or "").strip()
            if text:
                protected_task_ids.add(text)
        gen_pkg = str(item.get("generation_package_path") or "").strip()
        if gen_pkg:
            stem = Path(gen_pkg).stem.strip()
            if stem:
                protected_task_ids.add(stem)
        for out_candidate in (entry.get("original_output_path"), item.get("output_path")):
            out_text = str(out_candidate or "").strip()
            if out_text:
                protected_output_paths.append(Path(out_text).expanduser())
    return protected_task_ids, protected_output_paths


def _cleanup_expired_task_and_review_residuals(
    config: AppConfig,
    *,
    cutoff: float,
    protected_task_ids: set[str],
    protected_output_paths: list[Path],
) -> tuple[int, int]:
    deleted_tasks = 0
    removed_review_items = 0

    task_dir = _imagegen_task_dir(config)
    if task_dir.exists() and task_dir.is_dir():
        for task_path in sorted(task_dir.glob("*.json")):
            if task_path.name.endswith(".ark_result.json"):
                continue
            try:
                stat = task_path.stat()
                if stat.st_mtime >= cutoff:
                    continue
                record = json.loads(task_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            if isinstance(record.get("status"), dict) and record["status"].get("backend_running"):
                continue
            task_id = str(record.get("task_id") or task_path.stem).strip()
            if task_id in protected_task_ids or task_path.stem in protected_task_ids:
                continue
            out_root_text = str(record.get("output_root") or "").strip()
            if out_root_text:
                out_root = Path(out_root_text).expanduser()
                if any(_is_path_inside(orig_p, out_root) for orig_p in protected_output_paths):
                    continue
            for sidecar in (task_path, task_path.with_suffix(".jsonl"), task_path.with_suffix(".ark_result.json")):
                try:
                    if sidecar.exists():
                        sidecar.unlink()
                except OSError:
                    pass
            deleted_tasks += 1

    manifest_path = config.log_root / "review_manifest.json"
    if manifest_path.is_file():
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("items"), list):
            retained: list[dict] = []
            for item in payload["items"]:
                if not isinstance(item, dict):
                    continue
                out_text = str(item.get("output_path") or "").strip()
                item_task_id = str(item.get("task_id") or "").strip()
                gen_pkg = str(item.get("generation_package_path") or "").strip()
                gen_stem = Path(gen_pkg).stem.strip() if gen_pkg else ""
                is_protected = (
                    (item_task_id and item_task_id in protected_task_ids)
                    or (gen_stem and gen_stem in protected_task_ids)
                )
                if not is_protected and out_text:
                    out_path = Path(out_text).expanduser()
                    if any(_is_path_inside(out_path, p) or _is_path_inside(p, out_path) for p in protected_output_paths):
                        is_protected = True
                    elif not out_path.exists():
                        removed_review_items += 1
                        continue
                retained.append(item)
            if removed_review_items > 0:
                payload["items"] = retained
                payload["summary"] = PipelineService._review_summary(retained)
                _write_json_file_atomic(manifest_path, payload)

    return deleted_tasks, removed_review_items


def cleanup_temporary_user_files(config: AppConfig, *, now: float | None = None, retention_days: int = TEMPORARY_FILE_RETENTION_DAYS) -> dict:
    now_ts = now if now is not None else time.time()
    cutoff = now_ts - retention_days * 24 * 60 * 60
    selling_points_root = (config.output_root / "selling_points").resolve()
    protected_task_ids, protected_output_paths = _protected_review_trash_targets(config.log_root, now_ts=now_ts)

    def is_protected_path(path: Path) -> bool:
        if _is_path_inside(path, selling_points_root):
            return True
        return any(_is_path_inside(path, p) or _is_path_inside(p, path) for p in protected_output_paths)

    roots = [_product_uploads_root(config), _account_output_base_root(config)]
    deleted_files = 0
    deleted_dirs = 0
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if is_protected_path(path):
                continue
            if path.is_file() and path.stat().st_mtime < cutoff:
                try:
                    path.unlink()
                except OSError:
                    continue
                deleted_files += 1
                deleted_dirs += _remove_empty_parents(path.parent, root)
        for path in sorted([item for item in root.rglob("*") if item.is_dir()], key=lambda item: len(item.parts), reverse=True):
            if is_protected_path(path):
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.rmdir()
                    deleted_dirs += 1
            except OSError:
                continue

    deleted_tasks, removed_review_items = _cleanup_expired_task_and_review_residuals(
        config,
        cutoff=cutoff,
        protected_task_ids=protected_task_ids,
        protected_output_paths=protected_output_paths,
    )
    return {
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
        "deleted_tasks": deleted_tasks,
        "removed_review_items": removed_review_items,
        "retention_days": retention_days,
    }


def _safe_relative_upload_path(raw_path: str, product_name: str, fallback_name: str) -> Path | None:
    raw_path = str(raw_path or "").replace("\\", "/").strip("/")
    if not raw_path:
        raw_path = f"{product_name}/{fallback_name}" if product_name else fallback_name
    parts = [_safe_storage_segment(part) for part in raw_path.split("/") if part and part not in {".", ".."}]
    if not parts:
        return None
    relative = Path(*parts)
    if _is_hidden_storage_path(relative):
        return None
    if relative.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    return relative


def _product_upload_items(config: AppConfig, user: dict, *, accounts: list[dict] | None = None) -> list[dict]:
    roots: list[tuple[Path, dict | None]] = []
    if user.get("role") == "admin" and accounts is not None:
        for account in accounts:
            roots.append((_account_product_upload_root(config, account), account))
    else:
        roots.append((_account_product_upload_root(config, user), user))
    items = []
    for root, account in roots:
        if not root.exists():
            continue
        for product_dir in sorted([item for item in root.iterdir() if item.is_dir() and not _is_hidden_storage_path(item.relative_to(root))], key=lambda item: item.name):
            images = _image_files(product_dir)
            if not images:
                continue
            newest = max(image.stat().st_mtime for image in images)
            age_seconds = max(time.time() - newest, 0)
            days_left = max(TEMPORARY_FILE_RETENTION_DAYS - int(age_seconds // (24 * 60 * 60)), 0)
            item = {
                "product_name": product_dir.name,
                "product_root": str(root),
                "path": str(product_dir),
                "image_count": len(images),
                "updated_at": datetime.fromtimestamp(newest).isoformat(timespec="seconds"),
                "retention_days": TEMPORARY_FILE_RETENTION_DAYS,
                "days_left": days_left,
            }
            if account is not None:
                item["user_id"] = int(account.get("id", 0))
                item["username"] = str(account.get("username", ""))
            items.append(item)
    return sorted(items, key=lambda item: str(item.get("updated_at", "")), reverse=True)


def _product_upload_products(config: AppConfig, user: dict, *, accounts: list[dict] | None = None) -> list[dict]:
    roots: list[tuple[Path, dict]] = []
    if user.get("role") == "admin" and accounts is not None:
        roots = [(_account_product_upload_root(config, account), account) for account in accounts]
    else:
        roots = [(_account_product_upload_root(config, user), user)]
    products: list[dict] = []
    for root, account in roots:
        if not root.exists():
            continue
        for product in scan_product_root(root, use_visual_classifier=False):
            product_name = str(product.get("name", "")).strip()
            owner_id = int(account.get("id", 0))
            products.append(
                {
                    **product,
                    "product_root": str(root),
                    "owner_user_id": owner_id,
                    "owner_username": str(account.get("username", "")),
                    "selection_key": f"{owner_id}:{product_name}",
                }
            )
    return sorted(
        products,
        key=lambda item: (
            str(item.get("owner_username", "")).casefold(),
            str(item.get("name", "")).casefold(),
        ),
    )


def _account_product_upload_roots_for_user(config: AppConfig, user: dict, *, accounts: list[dict] | None = None) -> list[Path]:
    if user.get("role") == "admin" and accounts is not None:
        return [_account_product_upload_root(config, account) for account in accounts]
    return [_account_product_upload_root(config, user)]


def _new_imagegen_task_id(engine: str) -> str:
    return f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{engine}"


def _imagegen_task_display_id(record: Mapping[str, object]) -> str:
    existing = str(record.get("display_task_id", "")).strip()
    if existing.isdigit():
        return existing
    plan_id = str(record.get("plan_id", "")).strip()
    if plan_id.isdigit() and int(plan_id) > 0:
        return plan_id
    task_id = str(record.get("task_id", "")).strip()
    if not task_id:
        return ""
    # 上线前的少量历史任务没有计划号；给它们稳定的 5 位纯数字展示号，内部长编号保持不变。
    digest = int(hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:12], 16)
    return str(90000 + digest % 10000)


def _generation_fingerprints(package_path: Path) -> set[tuple[str, str, str, str, str]]:
    return {
        (
            str(row.get("product_name", "")).strip(),
            str(row.get("model_breed", "")).strip(),
            str(row.get("scene_id", "")).strip(),
            str(row.get("view", "")).strip(),
            prompt_version_label(row.get("prompt_version")),
        )
        for row in _read_jsonl(package_path)
        if str(row.get("product_name", "")).strip()
    }


def _generation_was_submitted(record: dict, package_path: Path) -> bool:
    if record.get("background_started_at") or record.get("status", {}).get("backend_running"):
        return True
    if package_path.with_suffix(".ark_result.json").exists():
        return True
    for row in _read_jsonl(package_path):
        if row.get("provider_billing") or (row.get("output_path") and Path(str(row["output_path"])).is_file()):
            return True
    return False


def _recent_duplicate_generation(state: WebAppState, package_path: Path, user_id: int | None, *, window_seconds: int = 15 * 60, provider: str = "ark", generation_model: str = "") -> dict | None:
    if user_id is None:
        return None
    fingerprints = _generation_fingerprints(package_path)
    if not fingerprints:
        return None
    now = datetime.now()
    for record in _imagegen_task_records(state, scope="recent"):
        if record.get("provider", "ark") != provider:
            continue
        if generation_model and (generation_model == SEEDREAM_55_MODEL) != (record.get("generation_model") == SEEDREAM_55_MODEL):
            continue
        if _imagegen_task_billing_user_id(record) != int(user_id):
            continue
        try:
            created_at = datetime.fromisoformat(str(record.get("created_at", "")))
        except ValueError:
            continue
        age_seconds = (now - created_at).total_seconds()
        if age_seconds < 0 or age_seconds >= window_seconds:
            continue
        previous_package = Path(str(record.get("package_path", ""))).expanduser()
        if previous_package == package_path or not previous_package.exists():
            continue
        if not _generation_was_submitted(record, previous_package):
            continue
        if fingerprints.intersection(_generation_fingerprints(previous_package)):
            return {
                "task_id": str(record.get("task_id", "")),
                "created_at": str(record.get("created_at", "")),
                "remaining_seconds": max(int(window_seconds - age_seconds), 1),
            }
    return None


def _write_json_file_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def _write_imagegen_task_record(
    state: WebAppState,
    *,
    task_id: str,
    engine: str,
    generation_model: str = "",
    package_path: Path,
    selected_products: list[str],
    model: str,
    scenes: list[str],
    output_root: Path | None,
    status: dict,
    models: list[str] | None = None,
    billing_metadata: dict | None = None,
    provider_endpoint_id: str = "",
    provider: str = "ark",
    provider_base_url: str = "",
    prompt_version: str = "",
) -> dict:
    record = {
        "task_id": task_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "engine": engine,
        "generation_model": generation_model or _generation_model_label({"engine": engine}),
        "prompt_version": prompt_version_label(prompt_version),
        "package_path": str(package_path),
        "selected_products": selected_products,
        "model": model,
        "models": models or ([model] if model else []),
        "scenes": scenes,
        "output_root": str(output_root) if output_root else "",
        "status": status,
        "provider_endpoint_id": provider_endpoint_id,
        "provider": _image_provider(provider),
        "provider_base_url": provider_base_url,
    }
    if billing_metadata:
        _apply_imagegen_billing_metadata(record, billing_metadata)
    record["display_task_id"] = _imagegen_task_display_id(record)
    task_dir = _imagegen_task_dir(state.config)
    _write_json_file_atomic(task_dir / f"{task_id}.json", record)
    with state.imagegen_task_cache_lock:
        state.imagegen_task_cache_at = 0.0
    return record


def _apply_imagegen_billing_metadata(record: dict, billing_metadata: dict) -> None:
    plan_id = billing_metadata.get("plan_id")
    previous_plan_id = record.get("plan_id")
    if plan_id is not None:
        record["plan_id"] = plan_id
        record["display_task_id"] = str(plan_id)
    if plan_id is not None and previous_plan_id is not None and str(previous_plan_id) != str(plan_id):
        record.pop("billing_settled", None)
        record.pop("settlement", None)
        status = record.get("status")
        if isinstance(status, dict):
            status.pop("billing_settled", None)
            status.pop("settlement", None)
    billing_user_id = billing_metadata.get("billing_user_id") or billing_metadata.get("user_id")
    if billing_user_id is not None:
        record["billing_user_id"] = billing_user_id
    billing = billing_metadata.get("billing")
    if isinstance(billing, dict):
        record["billing"] = dict(billing)
        estimated_image_count = billing_metadata.get("estimated_image_count")
        if estimated_image_count is not None:
            record["billing"]["estimated_image_count"] = estimated_image_count


def _imagegen_task_records(state: WebAppState, scope: str = "today") -> list[dict]:
    if scope != "today":
        return _load_imagegen_task_records(state, scope=scope)
    with state.imagegen_task_cache_lock:
        now = time.monotonic()
        if state.imagegen_task_cache_at and now - state.imagegen_task_cache_at < 5:
            return copy.deepcopy(state.imagegen_task_cache)
        records = _load_imagegen_task_records(state)
        state.imagegen_task_cache = copy.deepcopy(records)
        state.imagegen_task_cache_at = time.monotonic()
        return records


def _imagegen_billing_records(state: WebAppState) -> list[dict]:
    records = _imagegen_task_records(state, scope="all")
    known = {str(r.get("task_id", "")) for r in records}
    for path in (state.config.log_root / "imagegen_billing_archive").glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if str(record.get("task_id", "")) not in known:
                records.append(record)
        except (OSError, ValueError):
            continue
    return records


def _local_date_iso(raw_ts: object) -> str:
    text = str(raw_ts or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.isoformat(timespec="seconds")
    except ValueError:
        return text


def _selling_points_billing_records(state: WebAppState) -> list[dict]:
    events = read_selling_point_billing_events(state.config.log_root)
    grouped: dict[str, dict] = {}
    seen_task_ids: set[str] = set()

    for event in events:
        task_id = str(event.get("task_id") or "").strip()
        if not task_id:
            continue
        seen_task_ids.add(task_id)
        owner_user_id = event.get("owner_user_id")
        try:
            parsed_user_id = int(owner_user_id) if owner_user_id is not None and str(owner_user_id).strip() != "" else None
        except (TypeError, ValueError):
            parsed_user_id = None
        username = str(event.get("owner_username") or "").strip()
        model_name = str(event.get("model") or SP_DEFAULT_ARK_IMAGE_MODEL)
        created_at = _local_date_iso(event.get("recorded_at") or event.get("created_at") or "")
        record = grouped.setdefault(
            task_id,
            {
                "task_id": task_id,
                "created_at": _local_date_iso(event.get("created_at") or created_at),
                "billing_user_id": parsed_user_id,
                "user_id": parsed_user_id,
                "account_username": username,
                "provider": str(event.get("provider") or "ark"),
                "generation_model": model_name,
                "source_type": "selling_points",
                "success_output_count": 0,
                "billing_rows": [],
            },
        )
        confirmed_images = max(int(event.get("confirmed_images") or 0), 0)
        risk_images = max(int(event.get("risk_images") or 0), 0)
        record["success_output_count"] = int(record["success_output_count"]) + confirmed_images
        record["billing_rows"].append(
            {
                "product_name": str(event.get("product_name") or f"卖点图 · {event.get('style_name') or '卖点图'}"),
                "size": str(event.get("output_size") or ""),
                "output_width": event.get("output_width"),
                "output_height": event.get("output_height"),
                "view": str(event.get("lang") or ""),
                "scene_id": str(event.get("style_id") or ""),
                "provider_billing": {
                    "provider": str(event.get("provider") or "ark"),
                    "model": model_name,
                    "input_images": int(event.get("input_images") if event.get("input_images") is not None else 1),
                    "output_size": str(event.get("output_size") or ""),
                    "status": str(event.get("status") or "confirmed"),
                    "request_id": str(event.get("request_id") or ""),
                    "http_status": event.get("http_status"),
                    "confirmed_images": confirmed_images,
                    "risk_images": risk_images,
                    "error": str(event.get("error") or ""),
                    "recorded_at": created_at,
                },
            }
        )

    sp_root = state.config.output_root / "selling_points"
    if sp_root.is_dir():
        for meta_path in sp_root.glob("*/*/task.json"):
            try:
                task_rec = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(task_rec, dict):
                continue
            task_id = str(task_rec.get("task_id") or "").strip()
            if not task_id or task_id in seen_task_ids:
                continue
            render_mode = str(task_rec.get("render_mode") or "").strip().lower()
            if render_mode not in {"ark", "hybrid"}:
                continue
            seen_task_ids.add(task_id)
            owner_user_id = task_rec.get("owner_user_id")
            try:
                parsed_user_id = int(owner_user_id) if owner_user_id is not None and str(owner_user_id).strip() != "" else None
            except (TypeError, ValueError):
                parsed_user_id = None
            username = str(task_rec.get("owner_username") or "").strip()
            style_name = str(task_rec.get("style_name") or task_rec.get("style_id") or "卖点图")
            style_id = str(task_rec.get("style_id") or "")
            created_at = _local_date_iso(task_rec.get("created_at") or "")
            ratio = str(task_rec.get("aspect_ratio") or "3:4")
            ratio_cfg = SELLING_POINT_ASPECT_RATIOS.get(ratio) or SELLING_POINT_ASPECT_RATIOS["3:4"]
            outputs = [item for item in (task_rec.get("outputs") or []) if isinstance(item, dict)]
            billing_rows: list[dict] = []
            if render_mode == "ark":
                for out in outputs:
                    if str(out.get("engine") or "ark") != "ark":
                        continue
                    lang = str(out.get("lang") or "").strip()
                    model_name = str(out.get("model") or task_rec.get("model") or SP_DEFAULT_ARK_IMAGE_MODEL)
                    billing_rows.append(
                        {
                            "product_name": f"卖点图 · {style_name} · {lang.upper()}" if lang else f"卖点图 · {style_name}",
                            "size": str(ratio_cfg.get("ark_size") or ""),
                            "output_width": out.get("width"),
                            "output_height": out.get("height"),
                            "view": lang,
                            "scene_id": style_id,
                            "provider_billing": {
                                "provider": "ark",
                                "model": model_name,
                                "input_images": 1,
                                "output_size": str(ratio_cfg.get("ark_size") or ""),
                                "status": "confirmed",
                                "request_id": str(out.get("request_id") or ""),
                                "confirmed_images": 1,
                                "risk_images": 0,
                                "error": "",
                                "recorded_at": created_at,
                            },
                        }
                    )
            elif render_mode == "hybrid" and outputs:
                raw_model = str(task_rec.get("model") or SP_DEFAULT_ARK_IMAGE_MODEL).removesuffix("+precise")
                billing_rows.append(
                    {
                        "product_name": f"卖点图 · {style_name} · 扩图底图",
                        "size": str(ratio_cfg.get("outpaint_size") or ratio_cfg.get("ark_size") or ""),
                        "view": "outpaint",
                        "scene_id": style_id,
                        "provider_billing": {
                            "provider": "ark",
                            "model": raw_model,
                            "input_images": 1,
                            "output_size": str(ratio_cfg.get("outpaint_size") or ratio_cfg.get("ark_size") or ""),
                            "status": "confirmed",
                            "request_id": str(outputs[0].get("request_id") or ""),
                            "confirmed_images": 1,
                            "risk_images": 0,
                            "error": "",
                            "recorded_at": created_at,
                        },
                    }
                )
            if not billing_rows:
                continue
            grouped[task_id] = {
                "task_id": task_id,
                "created_at": created_at,
                "billing_user_id": parsed_user_id,
                "user_id": parsed_user_id,
                "account_username": username,
                "provider": "ark",
                "generation_model": str(task_rec.get("model") or SP_DEFAULT_ARK_IMAGE_MODEL),
                "source_type": "selling_points",
                "success_output_count": len(billing_rows),
                "billing_rows": billing_rows,
            }

    return list(grouped.values())


def _all_billing_records(state: WebAppState) -> list[dict]:
    return [*_imagegen_billing_records(state), *_selling_points_billing_records(state)]


def _load_imagegen_task_records(state: WebAppState, scope: str = "today") -> list[dict]:
    task_dir = _imagegen_task_dir(state.config)
    if not task_dir.exists():
        return []
    records = []
    today = datetime.now().strftime("%Y%m%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    def matches_scope(path):
        prefix = path.name[:8]
        if scope == "all" or not prefix.isdigit():
            return True
        if scope == "recent":
            return prefix in {today, yesterday}
        return prefix == today if scope == "today" else prefix < today
    record_paths = [path for path in task_dir.glob("*.json") if matches_scope(path)]
    known_record_stems = {path.stem for path in record_paths if not path.name.endswith(".ark_result.json")}
    for package_path in task_dir.glob("*.jsonl"):
        if not matches_scope(package_path):
            continue
        if package_path.stem not in known_record_stems:
            recovered = _recover_imagegen_task_record_from_package(package_path)
            if recovered is not None:
                _write_json_file_atomic(task_dir / f"{package_path.stem}.json", recovered)
                record_paths.append(task_dir / f"{package_path.stem}.json")
                known_record_stems.add(package_path.stem)
    for path in sorted(record_paths, reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        record["display_task_id"] = _imagegen_task_display_id(record)
        if not str(record.get("task_id", "")).strip() or not str(record.get("package_path", "")).strip():
            continue
        if bool(record.get("hidden_from_task_list")):
            continue
        package_path = Path(str(record.get("package_path", ""))).expanduser()
        if not package_path.exists() or not package_path.is_file():
            continue
        if package_path.exists():
            try:
                current_status = _status_for_imagegen_task(
                    state,
                    package_path,
                    str(record.get("engine", "")),
                    created_at=str(record.get("created_at", "")),
                )
                record["status"] = _merge_imagegen_task_status(record.get("status", {}), current_status)
                if _should_auto_import_imagegen_task(record):
                    summary = state.service.import_imagegen_batch_outputs(state.config, package_path)
                    record["last_auto_import_summary"] = summary
                    current_status = _status_for_imagegen_task(
                        state,
                        package_path,
                        str(record.get("engine", "")),
                        created_at=str(record.get("created_at", "")),
                    )
                    record["status"] = _merge_imagegen_task_status(record.get("status", {}), current_status)
                _stamp_imagegen_task_completion(record, package_path)
                record["review_stats"] = _review_stats_for_imagegen_task(state.config, package_path)
                _try_settle_imagegen_task(state, record, package_path)
                _attach_imagegen_task_bill_fields(state, record, package_path)
                _write_json_file_atomic(path, record)
            except Exception:  # noqa: BLE001
                record["status"] = record.get("status", {})
                record["review_stats"] = record.get("review_stats", {})
                _attach_imagegen_task_bill_fields(state, record, package_path)
        records.append(record)
    return records


def _recover_imagegen_task_record_from_package(package_path: Path) -> dict | None:
    jobs: list[dict] = []
    try:
        for line in package_path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text:
                continue
            payload = json.loads(text)
            if isinstance(payload, dict):
                jobs.append(payload)
    except Exception:  # noqa: BLE001
        return None
    if not jobs:
        return None
    output_paths = [Path(str(job.get("output_path", ""))).expanduser() for job in jobs if str(job.get("output_path", "")).strip()]
    return {
        "task_id": package_path.stem,
        "created_at": _imagegen_task_created_at_from_package(package_path),
        "engine": _imagegen_task_engine_from_package(package_path, jobs),
        "generation_model": _generation_model_label({"engine": _imagegen_task_engine_from_package(package_path, jobs)}),
        "package_path": str(package_path),
        "selected_products": _unique_task_job_values(jobs, "product_name", "product_id"),
        "model": _first_task_job_value(jobs, "model_label", "model_name", "model_id"),
        "models": _unique_task_job_values(jobs, "model_label", "model_name", "model_id"),
        "scenes": _unique_task_job_values(jobs, "scene_id", "scene_name"),
        "output_root": str(_common_output_root(output_paths)) if output_paths else "",
        "status": {
            "total": len(jobs),
            "output_exists": sum(1 for path in output_paths if path.exists()),
            "missing_outputs": sum(1 for path in output_paths if not path.exists()),
            "products": _unique_task_job_values(jobs, "product_name", "product_id"),
            "views": _unique_task_job_values(jobs, "view"),
            "scenes": _unique_task_job_values(jobs, "scene_id", "scene_name"),
        },
    }


def _imagegen_task_created_at_from_package(package_path: Path) -> str:
    match = re.match(r"^(\d{8})-(\d{6})-", package_path.stem)
    if match:
        date_text, time_text = match.groups()
        return f"{date_text[:4]}-{date_text[4:6]}-{date_text[6:8]}T{time_text[:2]}:{time_text[2:4]}:{time_text[4:6]}"
    return datetime.fromtimestamp(package_path.stat().st_mtime).isoformat(timespec="seconds")


def _imagegen_task_engine_from_package(package_path: Path, jobs: list[dict]) -> str:
    for part in reversed(package_path.stem.split("-")):
        if part in {"ark", "openai", "openai_official", "imagegen", "manual"}:
            return part
    for job in jobs:
        value = str(job.get("engine") or job.get("generation_engine") or "").strip()
        if value:
            return value
    return ""


def _first_task_job_value(jobs: list[dict], *keys: str) -> str:
    values = _unique_task_job_values(jobs, *keys)
    return values[0] if values else ""


def _unique_task_job_values(jobs: list[dict], *keys: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for job in jobs:
        for key in keys:
            value = str(job.get(key, "")).strip()
            if value and value not in seen:
                seen.add(value)
                values.append(value)
                break
    return values


def _common_output_root(paths: list[Path]) -> Path | None:
    if not paths:
        return None
    parents = [str(path.parent) for path in paths]
    try:
        return Path(os.path.commonpath(parents))
    except ValueError:
        return paths[0].parent


def _read_imagegen_task_record(path: Path) -> dict | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return record if isinstance(record, dict) else None


def _imagegen_task_record_for_task_id(state: WebAppState, task_id: str) -> dict | None:
    task_id = task_id.strip()
    if not task_id:
        return None
    task_path = _imagegen_task_dir(state.config) / f"{task_id}.json"
    if not task_path.exists():
        return None
    return _read_imagegen_task_record(task_path)


def _imagegen_task_record_for_package(state: WebAppState, package_path: Path) -> dict | None:
    task_dir = _imagegen_task_dir(state.config)
    if not task_dir.exists():
        return None
    target = str(package_path.expanduser().resolve())
    direct = task_dir / f"{package_path.stem}.json"
    if direct.exists():
        record = _read_imagegen_task_record(direct)
        if record and str(Path(str(record.get("package_path", ""))).expanduser().resolve()) == target:
            return record
    for path in task_dir.glob("*.json"):
        record = _read_imagegen_task_record(path)
        if not record:
            continue
        raw_pkg = str(record.get("package_path", "")).strip()
        if raw_pkg and str(Path(raw_pkg).expanduser().resolve()) == target:
            return record
    return None


def _imagegen_task_billing_user_id(record: dict) -> int | None:
    raw_user_id = record.get("billing_user_id", record.get("user_id"))
    if raw_user_id is None:
        return None
    try:
        return int(raw_user_id)
    except (TypeError, ValueError):
        return None


def _infer_imagegen_task_owner_from_outputs(record: dict, package_path: Path) -> int | None:
    candidates: list[str] = []
    for key in ("output_root", "output_path"):
        value = str(record.get(key, "")).strip()
        if value:
            candidates.append(value)
    status = record.get("status") if isinstance(record.get("status"), dict) else {}
    for key in ("output_root", "output_path", "package_path"):
        value = str(status.get(key, "")).strip() if isinstance(status, dict) else ""
        if value:
            candidates.append(value)
    try:
        for row in _read_jsonl(package_path):
            if not isinstance(row, dict):
                continue
            for key in ("output_path", "output_root"):
                value = str(row.get(key, "")).strip()
                if value:
                    candidates.append(value)
    except Exception:  # noqa: BLE001
        pass
    for text in candidates:
        match = re.search(r"/outputs/(\d+)-[^/]+/", text)
        if not match:
            continue
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            continue
    return None


def _attach_imagegen_task_bill_fields(state: WebAppState, record: dict, package_path: Path) -> None:
    user_id = _imagegen_task_billing_user_id(record)
    if user_id is None:
        inferred_user_id = _infer_imagegen_task_owner_from_outputs(record, package_path)
        if inferred_user_id is not None:
            record["billing_user_id"] = inferred_user_id
            user_id = inferred_user_id
    username = _platform_username_for_user_id(state, user_id)
    if user_id is not None:
        record["account_user_id"] = user_id
        record["account_username"] = username or ""
        record["account_label"] = f"{username} (#{user_id})" if username else f"#{user_id}"
    else:
        record["account_username"] = ""
        record["account_label"] = "未归属"

    rows = _read_jsonl(package_path)
    metrics = _imagegen_task_bill_metrics(record, rows)
    record.update(metrics)


def _imagegen_task_bill_metrics(record: dict, rows: list[dict]) -> dict:
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    submitted_count = _first_positive_int(
        len(rows),
        status.get("total"),
        record.get("estimated_image_count"),
        record.get("image_count"),
        record.get("record_count"),
        (record.get("billing") or {}).get("estimated_image_count") if isinstance(record.get("billing"), dict) else None,
    )
    success_output_count = min(submitted_count, _first_positive_int(status.get("output_exists"), status.get("imported")))
    missing_output_count = max(submitted_count - success_output_count, 0)
    cancelled_count = missing_output_count if _imagegen_task_was_cancelled(status) else 0
    duplicate_generation_count = _duplicate_imagegen_generation_count(rows)
    return {
        "submitted_count": submitted_count,
        "success_output_count": success_output_count,
        "missing_output_count": missing_output_count,
        "cancelled_count": cancelled_count,
        "file_deleted_count": missing_output_count,
        "duplicate_generation_count": duplicate_generation_count,
    }


def _first_positive_int(*values: object) -> int:
    for value in values:
        try:
            number = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if number > 0:
            return number
    return 0


def _imagegen_task_was_cancelled(status: dict) -> bool:
    if bool(status.get("cancelled")) or bool(status.get("cancel_requested")):
        return True
    diagnostic_type = str(status.get("diagnostic_type", "")).lower()
    return "cancel" in diagnostic_type


def _duplicate_imagegen_generation_count(rows: list[dict]) -> int:
    seen: dict[tuple[str, str, str, str], int] = {}
    for row in rows:
        key = (
            _first_row_text(row, "product_name", "product_id", "style_name"),
            _first_row_text(row, "model_label", "model_breed", "model_name", "model_id"),
            _first_row_text(row, "scene_id", "scene_name"),
            _first_row_text(row, "view", "view_name"),
        )
        if not any(key):
            continue
        seen[key] = seen.get(key, 0) + 1
    return sum(count - 1 for count in seen.values() if count > 1)


def _review_asset_events_path(state: WebAppState) -> Path:
    return state.config.log_root / REVIEW_ASSET_EVENTS_FILENAME


def _review_asset_event_user_id(user: Mapping[str, object] | None) -> int | None:
    if user is None:
        return None
    try:
        return int(user.get("id"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _read_review_asset_events(state: WebAppState) -> list[dict]:
    path = _review_asset_events_path(state)
    if not path.exists():
        return []
    events: list[dict] = []
    for row in _read_jsonl(path):
        if isinstance(row, dict):
            events.append(row)
    return events


def _append_review_asset_events(state: WebAppState, event_type: str, items: list[dict], user: Mapping[str, object] | None) -> int:
    if not items:
        return 0
    path = _review_asset_events_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat(timespec="seconds")
    user_id = _review_asset_event_user_id(user)
    username = str(user.get("username", "")) if user is not None else ""
    count = 0
    with path.open("a", encoding="utf-8") as handle:
        for item in items:
            job_id = str(item.get("job_id", "")).strip()
            if not job_id:
                continue
            payload = {
                "created_at": now,
                "event_type": event_type,
                "job_id": job_id,
                "user_id": user_id,
                "username": username,
                "product_name": str(item.get("product_name", "")),
                "output_path": str(item.get("output_path", "")),
            }
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            count += 1
    return count


def _downloaded_review_job_ids(state: WebAppState) -> set[str]:
    return {
        str(event.get("job_id", ""))
        for event in _read_review_asset_events(state)
        if str(event.get("event_type", "")) == "download" and str(event.get("job_id", ""))
    }


def _review_asset_event_summary(state: WebAppState, user_ids: set[int] | None = None) -> dict:
    events = _read_review_asset_events(state)
    now = datetime.now()
    today = now.date().isoformat()
    month = today[:7]
    year = today[:4]
    result = {
        "today": {"download": 0, "deleted_total": 0, "deleted_without_download": 0, "deleted_after_download": 0},
        "month": {"download": 0, "deleted_total": 0, "deleted_without_download": 0, "deleted_after_download": 0},
        "year": {"download": 0, "deleted_total": 0, "deleted_without_download": 0, "deleted_after_download": 0},
    }
    for event in events:
        if user_ids is not None:
            try:
                event_user_id = int(event.get("user_id"))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                event_user_id = None
            if event_user_id not in user_ids:
                continue
        event_type = str(event.get("event_type", ""))
        if event_type not in {"download", "deleted_without_download", "deleted_after_download"}:
            continue
        date_text = str(event.get("created_at", ""))
        for key, prefix in (("today", today), ("month", month), ("year", year)):
            if not date_text.startswith(prefix):
                continue
            result[key][event_type] += 1
            if event_type in {"deleted_without_download", "deleted_after_download"}:
                result[key]["deleted_total"] += 1
    return result


def _review_asset_tracking_started_at(state: WebAppState) -> datetime | None:
    started_at: datetime | None = None
    for event in _read_review_asset_events(state):
        try:
            event_time = datetime.fromisoformat(str(event.get("created_at", "")))
        except ValueError:
            continue
        if started_at is None or event_time < started_at:
            started_at = event_time
    return started_at


def _parse_date_filter(value: str | None) -> datetime.date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _date_in_range(date_text: str, start_date: datetime.date | None, end_date: datetime.date | None) -> bool:
    try:
        value = datetime.strptime(date_text[:10], "%Y-%m-%d").date()
    except ValueError:
        return False
    if start_date is not None and value < start_date:
        return False
    if end_date is not None and value > end_date:
        return False
    return True


def _operator_daily_consumption_summary(
    state: WebAppState,
    records: list[dict],
    user_ids: set[int] | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
) -> list[dict]:
    grouped: dict[tuple[str, int | None], dict[str, object]] = {}
    tracking_started_at = _review_asset_tracking_started_at(state)
    tracking_started_date = tracking_started_at.date() if tracking_started_at is not None else None

    def bucket(date_text: str, user_id: int | None, username: str) -> dict[str, object] | None:
        day = str(date_text or "")[:10]
        if not _date_in_range(day, start_date, end_date):
            return None
        if user_ids is not None and user_id not in user_ids:
            return None
        key = (day, user_id)
        if key not in grouped:
            grouped[key] = {
                "date": day,
                "user_id": user_id,
                "username": username or "未归属",
                "generated_count": 0,
                "download_count": 0,
                "deleted_total_count": 0,
                "deleted_without_download_count": 0,
                "deleted_after_download_count": 0,
                "waste_count": 0,
                "usage_rate": 0,
                "tracking_complete": True,
                "tracking_started_at": tracking_started_at.isoformat(timespec="seconds") if tracking_started_at is not None else "",
            }
        elif username and str(grouped[key].get("username", "")).startswith("#"):
            grouped[key]["username"] = username
        return grouped[key]

    for record in records:
        user_id = _imagegen_task_billing_user_id(record)
        username = str(record.get("account_username") or record.get("username") or record.get("account_label") or "").strip()
        item = bucket(str(record.get("created_at") or record.get("completed_at") or record.get("updated_at") or ""), user_id, username)
        if item is not None:
            item["generated_count"] = int(item["generated_count"]) + _first_positive_int(
                record.get("success_output_count"),
                (record.get("status") or {}).get("output_exists") if isinstance(record.get("status"), dict) else None,
                (record.get("status") or {}).get("imported") if isinstance(record.get("status"), dict) else None,
            )

    for event in _read_review_asset_events(state):
        try:
            event_user_id = int(event.get("user_id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            event_user_id = None
        username = str(event.get("username") or "").strip()
        item = bucket(str(event.get("created_at", "")), event_user_id, username)
        if item is None:
            continue
        event_type = str(event.get("event_type", ""))
        if event_type == "download":
            item["download_count"] = int(item["download_count"]) + 1
        elif event_type == "deleted_without_download":
            item["deleted_total_count"] = int(item["deleted_total_count"]) + 1
            item["deleted_without_download_count"] = int(item["deleted_without_download_count"]) + 1
        elif event_type == "deleted_after_download":
            item["deleted_total_count"] = int(item["deleted_total_count"]) + 1
            item["deleted_after_download_count"] = int(item["deleted_after_download_count"]) + 1

    rows = []
    for item in grouped.values():
        generated = int(item["generated_count"])
        downloaded = int(item["download_count"])
        try:
            row_date = datetime.strptime(str(item["date"]), "%Y-%m-%d").date()
        except ValueError:
            row_date = None
        item["tracking_complete"] = tracking_started_date is None or (row_date is not None and row_date > tracking_started_date)
        item["waste_count"] = max(generated - downloaded, 0)
        item["usage_rate"] = round((downloaded / generated) * 100, 1) if generated > 0 else 0
        rows.append(item)
    rows.sort(key=lambda row: (str(row["date"]), int(row["waste_count"]), int(row["generated_count"])), reverse=True)
    return rows


def _provider_cost_dashboard(
    state: WebAppState,
    records: list[dict],
    *,
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    visible_user_ids: set[int] | None = None,
    provider: str = "all",
    strict_visible_only: bool = False,
) -> dict:
    raw_provider = str(provider or "all").strip().lower()
    if raw_provider == "all":
        selected_provider = "all"
    else:
        selected_provider = _image_provider(raw_provider)
        records = [record for record in records if record.get("provider", "ark") == selected_provider]
    settings = _consumption_settings(state)
    people: dict[int, dict] = {}
    daily: dict[str, dict] = {}
    calls: list[dict] = []
    risk_tasks: list[dict] = []
    totals = {
        "confirmed_images": 0,
        "risk_images": 0,
        "historical_images": 0,
        "confirmed_cents": 0,
        "risk_cents": 0,
        "historical_cents": 0,
        "discounted_confirmed_cents": 0,
        "discounted_risk_cents": 0,
        "discounted_historical_cents": 0,
    }

    store = _platform_store(state)
    if hasattr(store, "execute"):
        if visible_user_ids:
            account_rows = store.execute(
                "SELECT id, username FROM users WHERE id = ANY(%s) ORDER BY id",
                ([int(item) for item in visible_user_ids],),
            ).fetchall()
        else:
            account_rows = []
        _rollback_platform_store(store)
    else:
        account_rows = [
            user for user in getattr(store, "users", {}).values()
            if visible_user_ids is not None and int(user.get("id", 0)) in visible_user_ids
        ]
    for account in account_rows:
        username = str(account.get("username", "")).strip()
        if username not in ACCOUNT_ENDPOINTS:
            continue
        user_id = int(account["id"])
        warning_line = int(settings["daily_warning_cents"].get(str(user_id), DEFAULT_DAILY_WARNING_CENTS))
        people[user_id] = {
            "user_id": user_id,
            "username": _display_account_name(username),
            "confirmed_images": 0,
            "risk_images": 0,
            "historical_images": 0,
            "confirmed_cents": 0,
            "risk_cents": 0,
            "historical_cents": 0,
            "discounted_confirmed_cents": 0,
            "discounted_risk_cents": 0,
            "discounted_historical_cents": 0,
            "daily_warning_cents": warning_line,
            "warning_triggered": False,
        }

    for record in records:
        created_at = str(record.get("created_at") or "")
        request_date = created_at[:10]
        if not _date_in_range(request_date, start_date, end_date):
            continue
        rec_provider = str(record.get("provider") or "ark")
        rec_provider_label = "OpenAI 官方" if rec_provider == "openai_official" else "OpenAI" if rec_provider == "openai" else "豆包"
        user_id = _imagegen_task_billing_user_id(record)
        if strict_visible_only and visible_user_ids is not None:
            if user_id is None or user_id not in visible_user_ids:
                continue
        if user_id is None:
            user_id = 0
            username = "未归属"
        else:
            username = _display_account_name(record.get("account_username") or _platform_username_for_user_id(state, user_id) or f"#{user_id}")
        unit_price = int((record.get("billing") or {}).get("unit_price_cents") or DEFAULT_IMAGE_UNIT_PRICE_CENTS)
        record_model = str(record.get("generation_model", "AI 生图"))
        record_unit_price = _estimate_model_unit_price_cents(
            provider=rec_provider,
            model=record_model,
            input_images=3 if ("5-5" in record_model or "5.5" in record_model) else 1,
            fallback_cents=unit_price,
        )
        warning_line = int(settings["daily_warning_cents"].get(str(user_id), DEFAULT_DAILY_WARNING_CENTS))
        person = people.setdefault(
            user_id,
            {
                "user_id": user_id,
                "username": username,
                "confirmed_images": 0,
                "risk_images": 0,
                "historical_images": 0,
                "confirmed_cents": 0,
                "risk_cents": 0,
                "historical_cents": 0,
                "discounted_confirmed_cents": 0,
                "discounted_risk_cents": 0,
                "discounted_historical_cents": 0,
                "daily_warning_cents": warning_line,
                "warning_triggered": False,
            },
        )
        day = daily.setdefault(request_date, {"date": request_date, "confirmed_cents": 0, "risk_cents": 0, "historical_cents": 0})
        inline_rows = record.get("billing_rows")
        if isinstance(inline_rows, list):
            package_rows = inline_rows
        else:
            package_path = Path(str(record.get("package_path", ""))).expanduser()
            package_rows = _read_jsonl(package_path) if package_path.exists() else []
        has_provider_ledger = any(isinstance(row.get("provider_billing"), dict) for row in package_rows)
        if not has_provider_ledger:
            status = record.get("status") if isinstance(record.get("status"), dict) else {}
            historical_images = max(int(status.get("output_exists") or 0), int(status.get("imported") or 0))
            historical_cents = historical_images * record_unit_price
            rec_disc, rec_disc_label = _model_contract_discount(rec_provider, record_model)
            discounted_historical_cents = int(round(historical_cents * rec_disc))
            for target in (totals, person):
                target["historical_images"] += historical_images
                target["historical_cents"] += historical_cents
                target["discounted_historical_cents"] += discounted_historical_cents
            day["historical_cents"] += historical_cents
            if historical_images:
                calls.append(
                    {
                        "task_id": str(record.get("task_id", "")),
                        "request_id": "",
                        "created_at": created_at,
                        "date": request_date,
                        "user_id": user_id,
                        "username": username,
                        "product_name": "、".join(str(item) for item in record.get("selected_products", [])[:2]),
                        "provider": rec_provider,
                        "provider_label": rec_provider_label,
                        "model": record_model,
                        "endpoint_id": "历史未记录",
                        "unit_price_cents": record_unit_price,
                        "discount_label": rec_disc_label,
                        "input_images": 0,
                        "confirmed_images": 0,
                        "risk_images": 0,
                        "historical_images": historical_images,
                        "confirmed_cents": 0,
                        "risk_cents": 0,
                        "historical_cents": historical_cents,
                        "discounted_confirmed_cents": 0,
                        "discounted_risk_cents": 0,
                        "discounted_historical_cents": discounted_historical_cents,
                        "status": "historical",
                        "status_label": "历史估算",
                    }
                )
            continue

        task_risk_cents = 0
        task_request_ids: list[str] = []
        for row in package_rows:
            billing = row.get("provider_billing") if isinstance(row.get("provider_billing"), dict) else None
            if billing is None:
                continue
            row_model = str(billing.get("model") or record_model)
            row_provider = str(billing.get("provider") or rec_provider)
            row_provider_label = "OpenAI 官方" if row_provider == "openai_official" else "OpenAI" if row_provider == "openai" else "豆包"
            row_refs = row.get("reference_images") if isinstance(row.get("reference_images"), list) else []
            inferred_inputs = len([item for item in row_refs if isinstance(item, dict) and str(item.get("path", "")).strip()])
            row_input_images = int(billing.get("input_images") if billing.get("input_images") is not None else (inferred_inputs or 1))
            row_unit_price = _estimate_model_unit_price_cents(
                provider=row_provider,
                model=row_model,
                input_images=row_input_images,
                output_size=billing.get("output_size") or row.get("size") or "",
                output_width=row.get("output_width"),
                output_height=row.get("output_height"),
                fallback_cents=unit_price,
            )
            confirmed_images = max(int(billing.get("confirmed_images") or 0), 0)
            risk_images = max(int(billing.get("risk_images") or 0), 0)
            confirmed_cents = confirmed_images * row_unit_price
            risk_cents = risk_images * row_unit_price
            row_disc, row_disc_label = _model_contract_discount(row_provider, row_model)
            discounted_confirmed_cents = int(round(confirmed_cents * row_disc))
            discounted_risk_cents = int(round(risk_cents * row_disc))
            for target in (totals, person):
                target["confirmed_images"] += confirmed_images
                target["risk_images"] += risk_images
                target["confirmed_cents"] += confirmed_cents
                target["risk_cents"] += risk_cents
                target["discounted_confirmed_cents"] += discounted_confirmed_cents
                target["discounted_risk_cents"] += discounted_risk_cents
            day["confirmed_cents"] += confirmed_cents
            day["risk_cents"] += risk_cents
            task_risk_cents += risk_cents
            if billing.get("request_id"):
                task_request_ids.append(str(billing.get("request_id")))
            status = str(billing.get("status", ""))
            calls.append(
                {
                    "task_id": str(record.get("task_id", "")),
                    "request_id": str(billing.get("request_id", "")),
                    "created_at": str(billing.get("recorded_at") or created_at),
                    "date": request_date,
                    "user_id": user_id,
                    "username": username,
                    "product_name": str(row.get("product_name") or ""),
                    "provider": row_provider,
                    "provider_label": row_provider_label,
                    "model": row_model,
                    "endpoint_id": str(record.get("provider_endpoint_id") or _account_ark_endpoint_id(state, {"id": user_id, "username": _platform_username_for_user_id(state, user_id)})),
                    "unit_price_cents": row_unit_price,
                    "discount_label": row_disc_label,
                    "input_images": row_input_images,
                    "confirmed_images": confirmed_images,
                    "risk_images": risk_images,
                    "historical_images": 0,
                    "confirmed_cents": confirmed_cents,
                    "risk_cents": risk_cents,
                    "historical_cents": 0,
                    "discounted_confirmed_cents": discounted_confirmed_cents,
                    "discounted_risk_cents": discounted_risk_cents,
                    "discounted_historical_cents": 0,
                    "status": status,
                    "status_label": "待确认" if status == "uncertain" else "正常返回" if status == "confirmed" else "明确失败",
                    "error": str(billing.get("error", "")),
                    "view": str(row.get("view", "")),
                    "scene": str(row.get("scene_id", "")),
                    "usage": billing.get("usage", {}),
                }
            )
        if task_risk_cents:
            risk_tasks.append(
                {
                    "task_id": str(record.get("task_id", "")),
                    "created_at": created_at,
                    "user_id": user_id,
                    "username": username,
                    "risk_cents": task_risk_cents,
                    "request_ids": task_request_ids,
                    "message": "返回结果不确定，系统不会自动重试。",
                }
            )

    for person in people.values():
        maximum = int(person["confirmed_cents"]) + int(person["risk_cents"]) + int(person["historical_cents"])
        person["maximum_cents"] = maximum
        person["discounted_maximum_cents"] = (
            int(person["discounted_confirmed_cents"])
            + int(person["discounted_risk_cents"])
            + int(person["discounted_historical_cents"])
        )
        warning_line = int(person["daily_warning_cents"])
        person["warning_percent"] = round(maximum / warning_line * 100, 1) if warning_line else 0
        person["warning_triggered"] = maximum >= warning_line
    totals["maximum_cents"] = totals["confirmed_cents"] + totals["risk_cents"] + totals["historical_cents"]
    totals["discounted_maximum_cents"] = (
        totals["discounted_confirmed_cents"]
        + totals["discounted_risk_cents"]
        + totals["discounted_historical_cents"]
    )
    calls.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    risk_tasks.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    for call in calls:
        if not call.get("provider"):
            call["provider"] = "ark" if selected_provider == "all" else selected_provider
            call["provider_label"] = "OpenAI 官方" if call["provider"] == "openai_official" else "OpenAI" if call["provider"] == "openai" else "豆包"
    provider_label = (
        "全部服务商"
        if selected_provider == "all"
        else "OpenAI 官方" if selected_provider == "openai_official" else "OpenAI" if selected_provider == "openai" else "豆包"
    )
    billing_note = (
        "按 OpenAI Image 2 实测单价（¥0.15/张，无协议折扣）实时估算，最终以服务商账单为准。"
        if selected_provider in {"openai", "openai_official"}
        else "按各模型实时估算（展示折前消耗与预计合同折后实耗：Seedream 5.5 享9折、Seedream 5.0 享8折、OpenAI Image 2 ¥0.15/张），最终以服务商账单为准。"
    )
    return {
        "provider": selected_provider,
        "provider_label": provider_label,
        "totals": totals,
        "people": sorted(people.values(), key=lambda item: int(item["maximum_cents"] or 0), reverse=True),
        "daily": sorted(daily.values(), key=lambda item: str(item["date"])),
        "risk_tasks": risk_tasks,
        "calls": calls[:200],
        "billing_note": billing_note,
    }


def _first_row_text(row: dict, *keys: str) -> str:
    for key in keys:
        value = str(row.get(key, "")).strip()
        if value:
            return value
    return ""


def _visible_imagegen_task_records(records: list[dict], user: dict | None, *, account_mode_enabled: bool, can_manage_user=None) -> list[dict]:
    if not account_mode_enabled:
        return records
    if user is None:
        return []
    if user.get("role") == "admin":
        if can_manage_user is None:
            return records
        visible = []
        for record in records:
            billing_user_id = _imagegen_task_billing_user_id(record)
            if billing_user_id is None or can_manage_user(billing_user_id):
                visible.append(record)
        return visible
    try:
        current_user_id = int(user["id"])
    except (KeyError, TypeError, ValueError):
        return []
    return [_public_imagegen_task_record(record) for record in records if _imagegen_task_billing_user_id(record) == current_user_id]


def _public_imagegen_task_record(record: dict) -> dict:
    payload = dict(record)
    task_id = str(payload.get("task_id", "")).strip()
    if task_id:
        payload["package_ref"] = task_id
    payload.pop("package_path", None)
    payload.pop("output_root", None)
    status = payload.get("status")
    if isinstance(status, dict):
        status_payload = dict(status)
        status_payload.pop("package_path", None)
        missing_items = []
        for item in status_payload.get("missing_items", []) or []:
            if not isinstance(item, dict):
                continue
            item_payload = dict(item)
            item_payload.pop("output_path", None)
            missing_items.append(item_payload)
        if "missing_items" in status_payload:
            status_payload["missing_items"] = missing_items
        payload["status"] = status_payload
    return payload


def _public_imagegen_status(status: dict) -> dict:
    payload = dict(status or {})
    payload.pop("package_path", None)
    for field in ("missing_items", "failed_items", "stale_items"):
        if field not in payload:
            continue
        items = []
        for item in payload.get(field) or []:
            if not isinstance(item, dict):
                continue
            item_payload = dict(item)
            item_payload.pop("output_path", None)
            items.append(item_payload)
        payload[field] = items
    return payload


def _public_imagegen_summary(summary: dict) -> dict:
    payload = dict(summary or {})
    payload.pop("package_path", None)
    payload.pop("manifest_path", None)
    return payload


_PUBLIC_ASSET_MEDIA_FIELDS = {
    "thumbnail",
    "preview",
    "front",
    "back",
    "side",
    "standing_front",
    "standing_side",
    "sitting_front",
    "sitting_side",
    "sitting_back",
}


def _public_asset_libraries(libraries: dict) -> dict:
    payload = {}
    for key, items in dict(libraries or {}).items():
        if not isinstance(items, list):
            payload[key] = items
            continue
        asset_type = "model" if key == "models" else "scene" if key == "scenes" else key
        payload[key] = [_public_asset_library_item(asset_type, item) for item in items if isinstance(item, dict)]
    return payload


def _public_asset_library_item(asset_type: str, item: dict) -> dict:
    payload = dict(item)
    asset_id = str(payload.get("id") or payload.get("selection_key") or payload.get("name") or "").strip()
    for key in _PUBLIC_ASSET_MEDIA_FIELDS:
        if payload.get(key) and asset_id:
            payload[key] = f"/media?asset={quote(asset_type)}&id={quote(asset_id)}&field={quote(key)}"
        else:
            payload.pop(key, None)
    payload.pop("path", None)
    return payload


def _public_product_scan_payload(payload: dict) -> dict:
    public_payload = dict(payload)
    public_payload["root"] = ""
    public_payload["products"] = [_public_product_item(product) for product in payload.get("products", []) if isinstance(product, dict)]
    return public_payload


def _public_product_item(product: dict) -> dict:
    payload = dict(product)
    product_name = str(payload.get("name", "")).strip()
    payload.pop("path", None)
    payload["mapping"] = {}
    public_images = []
    for index, image in enumerate(payload.get("images", []) or []):
        if not isinstance(image, dict):
            continue
        image_payload = dict(image)
        image_payload.pop("path", None)
        if image_payload.get("thumbnail") and product_name:
            image_payload["thumbnail"] = f"/media?asset=product&product={quote(product_name)}&image={index}"
        else:
            image_payload.pop("thumbnail", None)
        public_images.append(image_payload)
    payload["images"] = public_images
    views = {}
    for key, view in dict(payload.get("views", {}) or {}).items():
        if not isinstance(view, dict):
            continue
        view_payload = dict(view)
        view_payload.pop("path", None)
        if view_payload.get("thumbnail") and product_name:
            view_payload["thumbnail"] = f"/media?asset=product&product={quote(product_name)}&field={quote(str(key))}"
        else:
            view_payload.pop("thumbnail", None)
        views[key] = view_payload
    payload["views"] = views
    return payload


def _asset_media_path_from_query(config: AppConfig, query: dict[str, list[str]], preferences: dict[str, str] | None = None) -> Path | None:
    asset_type = str(query.get("asset", [""])[0]).strip()
    if asset_type == "product":
        return _product_media_path_from_query(config, query, preferences=preferences)
    asset_id = str(query.get("id", [""])[0]).strip()
    field = str(query.get("field", ["thumbnail"])[0]).strip() or "thumbnail"
    if asset_type not in {"model", "scene"} or not asset_id or field not in _PUBLIC_ASSET_MEDIA_FIELDS:
        return None
    libraries = scan_asset_libraries(config)
    items = libraries.get("models" if asset_type == "model" else "scenes", [])
    for item in items:
        if not isinstance(item, dict):
            continue
        identifiers = {
            str(item.get("id", "")).strip(),
            str(item.get("selection_key", "")).strip(),
            str(item.get("name", "")).strip(),
        }
        if asset_id not in identifiers:
            continue
        media_url = str(item.get(field, "")).strip()
        if not media_url:
            return None
        media_query = parse_qs(urlparse(media_url).query)
        path_text = str(media_query.get("path", [""])[0]).strip()
        return Path(unquote(path_text)).expanduser() if path_text else None
    return None


def _product_media_path_from_query(config: AppConfig, query: dict[str, list[str]], preferences: dict[str, str] | None = None) -> Path | None:
    product_name = str(query.get("product", [""])[0]).strip()
    if not product_name:
        return None
    product_root_text = str((preferences or _load_web_ui_preferences(config)).get("product_root", "")).strip()
    if not product_root_text:
        return None
    products = scan_product_root(Path(product_root_text).expanduser(), use_visual_classifier=False)
    product = next((item for item in products if str(item.get("name", "")) == product_name), None)
    if not product:
        return None
    image_text = str(query.get("image", [""])[0]).strip()
    if image_text:
        try:
            image_index = int(image_text)
        except ValueError:
            return None
        images = product.get("images", [])
        if image_index < 0 or image_index >= len(images):
            return None
        path_text = str(images[image_index].get("path", "")).strip() if isinstance(images[image_index], dict) else ""
        return Path(path_text).expanduser() if path_text else None
    field = str(query.get("field", [""])[0]).strip()
    view = dict(product.get("views", {}) or {}).get(field)
    path_text = str(view.get("path", "")).strip() if isinstance(view, dict) else ""
    return Path(path_text).expanduser() if path_text else None


def _visible_review_payload(
    state: WebAppState,
    review: dict,
    user: dict | None,
    *,
    account_mode_enabled: bool,
    account_mode_required: bool = False,
    can_manage_user=None,
) -> dict:
    if not account_mode_enabled:
        return review
    if user is None:
        filtered_items: list[dict] = []
    elif user.get("role") == "admin":
        if can_manage_user is None:
            return review
        filtered_items = []
        for item in review.get("items", []):
            if not isinstance(item, dict):
                continue
            record = _review_item_task_record(state, item)
            if record is None:
                filtered_items.append(_review_item_with_safe_output_url(item))
                continue
            billing_user_id = _imagegen_task_billing_user_id(record)
            if billing_user_id is None or can_manage_user(billing_user_id):
                filtered_items.append(_review_item_with_operator(state, item, record))
    else:
        try:
            current_user_id = int(user["id"])
        except (KeyError, TypeError, ValueError):
            filtered_items = []
        else:
            filtered_items = []
            for item in review.get("items", []):
                if not isinstance(item, dict):
                    continue
                record = _review_item_task_record(state, item)
                billing_user_id = _imagegen_task_billing_user_id(record) if record is not None else None
                if record is not None and billing_user_id == current_user_id:
                    filtered_items.append(_public_review_item(_review_item_with_operator(state, item, record)))
    filtered = dict(review)
    if user is None or user.get("role") != "admin":
        filtered.pop("manifest_path", None)
    filtered["items"] = filtered_items
    filtered["summary"] = PipelineService._review_summary(filtered_items)
    return filtered


def _review_item_task_record(state: WebAppState, item: dict) -> dict | None:
    package_path_text = str(item.get("generation_package_path", "")).strip()
    if package_path_text:
        record = _imagegen_task_record_for_package(state, Path(package_path_text).expanduser())
        if record is not None:
            return record
    product_name = str(item.get("product_name", "")).strip()
    if product_name:
        task_path = state.config.log_root / "imagegen_tasks" / f"{product_name}.json"
        if task_path.exists():
            try:
                payload = json.loads(task_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                return None
            return payload if isinstance(payload, dict) else None
    return None


def _platform_username_for_user_id(state: WebAppState, user_id: int | None) -> str:
    if user_id is None:
        return ""
    store = _platform_store(state)
    if hasattr(store, "execute"):
        try:
            row = store.execute("SELECT username FROM users WHERE id = %s", (int(user_id),)).fetchone()
        except Exception:  # noqa: BLE001
            _rollback_platform_store(store)
            return ""
        _rollback_platform_store(store)
        return str(row.get("username", "")) if row else ""
    for user in getattr(store, "users", {}).values():
        try:
            if int(user.get("id")) == int(user_id):
                return str(user.get("username", ""))
        except (TypeError, ValueError):
            continue
    return ""


def _review_item_with_operator(state: WebAppState, item: dict, record: dict | None = None) -> dict:
    payload = _review_item_with_safe_output_url(item)
    record = record if record is not None else _review_item_task_record(state, item)
    user_id = _imagegen_task_billing_user_id(record) if record is not None else None
    if record is not None and not str(payload.get("generation_model") or "").strip():
        payload["generation_model"] = str(record.get("generation_model") or "")
    if user_id is not None:
        payload["operator_user_id"] = user_id
        payload["operator_username"] = _platform_username_for_user_id(state, user_id)
    return payload


def _review_item_with_safe_output_url(item: dict) -> dict:
    payload = dict(item)
    output_path_text = str(payload.get("output_path", "")).strip()
    output_suffix = Path(output_path_text).suffix.lower() if output_path_text else ""
    if output_suffix and output_suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        payload["output_suffix"] = output_suffix
    job_id = str(payload.get("job_id", "")).strip()
    if output_path_text and job_id and not str(payload.get("output_url", "")).strip():
        payload["output_url"] = f"/media?reviewJob={quote(job_id)}"
    return payload


def _review_item_scope_value(item: dict) -> str:
    for key in ("generation_package_path", "generation_task_id", "task_id"):
        value = str(item.get(key, "")).strip()
        if value:
            return f"{key}:{value}"
    return ""


def _review_scope_job_ids(config: AppConfig, job_id: str, scope: str) -> list[str]:
    if scope != "task":
        return [job_id]
    review = _load_review_payload(config)
    target = None
    for item in review.get("items", []):
        if isinstance(item, dict) and str(item.get("job_id", "")) == job_id:
            target = item
            break
    if target is None:
        return [job_id]
    scope_value = _review_item_scope_value(target)
    if not scope_value:
        return [job_id]
    job_ids = [
        str(item.get("job_id", ""))
        for item in review.get("items", [])
        if isinstance(item, dict) and str(item.get("job_id", "")) and _review_item_scope_value(item) == scope_value
    ]
    return job_ids or [job_id]


def _public_review_item(item: dict) -> dict:
    payload = _review_item_with_safe_output_url(item)
    for key in ("output_path", "generation_package_path", "input_root"):
        payload.pop(key, None)
    return payload


def _should_auto_import_imagegen_task(record: dict) -> bool:
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    total = int(status.get("total") or 0)
    pending_import = int(status.get("pending_import") or 0)
    output_exists = int(status.get("output_exists") or 0)
    imported = int(status.get("imported") or 0)
    import_was_requested = bool(record.get("auto_import_requested")) or imported > 0
    return import_was_requested and total > 0 and pending_import > 0 and output_exists > imported


def _mark_imagegen_task_import_requested(state: WebAppState, package_path: Path) -> None:
    task_path = _imagegen_task_record_path_for_package(state, package_path)
    if not task_path:
        return
    try:
        record = json.loads(task_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    record["auto_import_requested"] = True
    record["last_import_requested_at"] = datetime.now().isoformat(timespec="seconds")
    _write_json_file_atomic(task_path, record)


def _stamp_imagegen_task_completion(record: dict, package_path: Path) -> None:
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    total = int(status.get("total") or 0)
    output_exists = int(status.get("output_exists") or 0)
    if total > 0 and output_exists >= total and not str(record.get("completed_at", "")).strip():
        record["completed_at"] = _imagegen_task_completed_at_from_outputs(package_path) or datetime.now().isoformat(timespec="seconds")


def _imagegen_task_completed_at_from_outputs(package_path: Path) -> str:
    latest_mtime = 0.0
    for row in _read_jsonl(package_path):
        output_path = Path(str(row.get("output_path", ""))).expanduser()
        if output_path.exists():
            latest_mtime = max(latest_mtime, output_path.stat().st_mtime)
    if not latest_mtime:
        return ""
    return datetime.fromtimestamp(latest_mtime).isoformat(timespec="seconds")


def _imagegen_task_record_path_for_package(state: WebAppState, package_path: Path) -> Path | None:
    task_dir = _imagegen_task_dir(state.config)
    if not task_dir.exists():
        return None
    target = str(package_path.expanduser().resolve())
    for path in task_dir.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        raw_pkg = str(record.get("package_path", "")).strip()
        if raw_pkg and str(Path(raw_pkg).expanduser().resolve()) == target:
            return path
    return None


def _persist_imagegen_task_status(state: WebAppState, package_path: Path, status: dict) -> dict:
    task_path = _imagegen_task_record_path_for_package(state, package_path)
    if not task_path:
        return status
    try:
        record = json.loads(task_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return status
    merged = _merge_imagegen_task_status(record.get("status", {}), status)
    record["status"] = merged
    record["review_stats"] = _review_stats_for_imagegen_task(state.config, package_path)
    _try_settle_imagegen_task(state, record, package_path)
    if record.get("settlement"):
        merged["settlement"] = record["settlement"]
    if record.get("billing_settled"):
        merged["billing_settled"] = True
    _write_json_file_atomic(task_path, record)
    return merged


def _mark_imagegen_task_background_state(state: WebAppState, package_path: Path, *, running: bool, message: str = "") -> None:
    task_path = _imagegen_task_record_path_for_package(state, package_path)
    if not task_path:
        return
    try:
        record = json.loads(task_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    now = datetime.now().isoformat(timespec="seconds")
    if running:
        record["allow_auto_resume"] = False
        record["background_started_at"] = now
        status["backend_running"] = True
        if message:
            status["diagnostic_message"] = message
    else:
        record["allow_auto_resume"] = False
        record["background_finished_at"] = now
        status["backend_running"] = False
    record["status"] = status
    _write_json_file_atomic(task_path, record)


def _attach_imagegen_task_billing_metadata(state: WebAppState, package_path: Path, billing_metadata: dict | None) -> bool:
    if not billing_metadata:
        return False
    task_path = _imagegen_task_record_path_for_package(state, package_path)
    if not task_path:
        return False
    try:
        record = json.loads(task_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    _apply_imagegen_billing_metadata(record, billing_metadata)
    _write_json_file_atomic(task_path, record)
    return True


def _try_settle_imagegen_task(state: WebAppState, record: dict, package_path: Path) -> dict | None:
    if record.get("billing_settled") and isinstance(record.get("settlement"), dict):
        status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
        status["settlement"] = record["settlement"]
        status["billing_settled"] = True
        record["status"] = status
        return record["settlement"]

    plan_id = record.get("plan_id")
    billing_user_id = record.get("billing_user_id") or record.get("user_id")
    if plan_id is None or billing_user_id is None:
        return None
    billing = record.get("billing", {}) if isinstance(record.get("billing"), dict) else {}
    estimated_image_count = int(billing.get("estimated_image_count") or 0)
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    status_total = int(status.get("total") or 0)
    if estimated_image_count <= 0:
        estimated_image_count = status_total
    if estimated_image_count <= 0:
        return None

    success_count = max(int(status.get("imported") or 0), int(status.get("output_exists") or 0))
    success_count = min(success_count, estimated_image_count)
    if not _imagegen_task_has_final_status(state, record, package_path, estimated_image_count, success_count):
        return None
    failed_count = max(estimated_image_count - success_count, 0)

    store = _platform_store(state)
    try:
        plan_billing = _generation_plan_billing_snapshot(store, int(plan_id), int(billing_user_id))
        unit_price_cents = int(billing.get("unit_price_cents") or plan_billing.get("unit_price_cents") or 0)
        reserved_amount_cents = int(billing.get("reserved_amount_cents") or plan_billing.get("reserved_amount_cents") or 0)
        final_amount_cents = unit_price_cents * success_count
        refund_amount_cents = 0
        PlanService(store).mark_completed(
            int(plan_id),
            user_id=int(billing_user_id),
            success_count=success_count,
            failed_count=failed_count,
            final_amount_cents=final_amount_cents,
            refund_amount_cents=refund_amount_cents,
        )
        PlanService(store).mark_record_results(
            int(plan_id),
            user_id=int(billing_user_id),
            success_count=success_count,
            failed_count=failed_count,
        )
        if status.get("diagnostic_type") == "image_size_mismatch":
            # Keep provider billing evidence intact; this is the delivery result.
            store.execute(
                "UPDATE generation_plans SET status = 'failed' WHERE id = %s AND user_id = %s",
                (int(plan_id), int(billing_user_id)),
            )
    except Exception:
        _rollback_platform_store(store)
        raise
    else:
        _commit_platform_store(store)
    summary = {
        "final_amount_cents": final_amount_cents,
        "refund_amount_cents": refund_amount_cents,
        "success_count": success_count,
        "failed_count": failed_count,
    }
    record["billing_settled"] = True
    record["settlement"] = summary
    status["settlement"] = summary
    status["billing_settled"] = True
    record["status"] = status
    return summary


def _imagegen_task_has_final_status(
    state: WebAppState,
    record: dict,
    package_path: Path,
    estimated_image_count: int,
    success_count: int,
) -> bool:
    if success_count >= estimated_image_count:
        return True
    package_key = str(package_path.expanduser())
    with state.lock:
        is_running = package_key in state.ark_running_packages
    if is_running:
        return False
    status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
    diagnostic_type = str(status.get("diagnostic_type", ""))
    if diagnostic_type in {"complete", "ark_generation_failed", "image_size_mismatch"}:
        return True
    return bool(record.get("auto_import_requested") and int(status.get("pending_import") or 0) == 0)


def _merge_imagegen_task_status(previous: dict, current: dict) -> dict:
    merged = dict(current or {})
    previous = previous or {}
    if current.get("size_mismatch_count"):
        return merged
    previous_total = int(previous.get("total") or 0)
    previous_output_exists = int(previous.get("output_exists") or 0)
    previous_imported = int(previous.get("imported") or 0)
    if current.get("diagnostic_type") == "stale_existing_outputs" and "fresh_output_exists" in current and not (
        previous.get("diagnostic_type") == "complete"
        and previous_total
        and previous_output_exists >= previous_total
        and previous_imported >= previous_total
    ):
        return merged
    total = max(int(previous.get("total") or 0), int(current.get("total") or 0))
    output_exists = max(int(previous.get("output_exists") or 0), int(current.get("output_exists") or 0))
    imported = int(current.get("imported") or 0) if "imported" in current else int(previous.get("imported") or 0)
    pending_import = max(0, output_exists - imported)
    missing_outputs = max(0, total - output_exists)
    merged.update(
        {
            "total": total,
            "output_exists": output_exists,
            "missing_outputs": missing_outputs,
            "imported": imported,
            "pending_import": pending_import,
        }
    )
    if previous.get("cancelled") or previous.get("cancel_requested"):
        merged["cancelled"] = bool(previous.get("cancelled") or current.get("cancelled"))
        merged["cancel_requested"] = bool(previous.get("cancel_requested") or current.get("cancel_requested"))
    if total and output_exists >= total and imported >= output_exists:
        merged["diagnostic_type"] = "complete"
        merged["diagnostic_message"] = "任务记录显示图片已全部生成并已导入审核；即使成品图已被移动，历史完成数也会保留。"
        merged["missing_items"] = []
    elif total and output_exists >= total:
        merged["diagnostic_type"] = "pending_import"
        merged["diagnostic_message"] = f"任务记录显示图片已全部生成，还有 {pending_import} 张待导入审核。"
    return merged


def _review_stats_for_imagegen_task(config: AppConfig, package_path: Path) -> dict:
    manifest_path = config.log_root / "review_manifest.json"
    if not manifest_path.exists():
        return {"total": 0, "reviewed": 0, "approved": 0, "pending_review": 0, "revision_requested": 0, "needs_regeneration": 0}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"total": 0, "reviewed": 0, "approved": 0, "pending_review": 0, "revision_requested": 0, "needs_regeneration": 0}
    task_outputs = {str(Path(str(row.get("output_path", ""))).expanduser()) for row in _read_jsonl(package_path) if str(row.get("output_path", "")).strip()}
    items = [
        item
        for item in manifest.get("items", [])
        if str(Path(str(item.get("output_path", ""))).expanduser()) in task_outputs
        or str(Path(str(item.get("generation_package_path", ""))).expanduser()) == str(package_path.expanduser())
    ]
    pending_review = sum(1 for item in items if item.get("review_status") == "pending_review")
    approved = sum(1 for item in items if item.get("review_status") == "approved")
    revision_requested = sum(1 for item in items if item.get("review_status") == "revision_requested")
    needs_regeneration = sum(1 for item in items if item.get("review_status") == "needs_regeneration")
    reviewed = approved + revision_requested + needs_regeneration
    return {
        "total": len(items),
        "reviewed": reviewed,
        "approved": approved,
        "pending_review": pending_review,
        "revision_requested": revision_requested,
        "needs_regeneration": needs_regeneration,
    }


def _status_for_imagegen_task(state: WebAppState, package_path: Path, engine: str = "", created_at: str = "") -> dict:
    status = state.service.imagegen_batch_status(state.config, package_path)
    if engine:
        status["engine"] = engine
    if status.get("size_mismatch_count"):
        with state.lock:
            status["backend_running"] = str(package_path.expanduser()) in state.ark_running_packages
        return status
    if created_at:
        status = _mark_stale_existing_outputs(package_path, status, created_at)
    if engine == "ark":
        with state.lock:
            is_running = str(package_path.expanduser()) in state.ark_running_packages
        result_exists = _ark_result_exists(package_path)
        status["backend_running"] = is_running
        status["ark_result_exists"] = result_exists
        ark_error = "" if is_running else _ark_result_error(package_path)
        total = int(status.get("total") or 0)
        output_exists = int(status.get("output_exists") or 0)
        missing_outputs = int(status.get("missing_outputs") or max(0, total - output_exists))
        if ark_error:
            status["diagnostic_type"] = "ark_api_key_missing" if "ARK_API_KEY" in ark_error else "ark_generation_failed"
            status["diagnostic_message"] = (
                "上次启动失败：AI 生图密钥当时未加载，任务没有真正开始。如果已经配置好 Key，请点击“重启生成”重新开始。"
                if "ARK_API_KEY" in ark_error
                else f"AI 生图后台执行失败：{ark_error}"
            )
        elif not is_running and not result_exists and total and output_exists > 0 and missing_outputs > 0:
            status["diagnostic_type"] = "ark_interrupted_partial_generation"
            status["diagnostic_message"] = (
                f"AI 生图任务已中断：只生成 {output_exists}/{total} 张，剩余 {missing_outputs} 张未落图。"
                "这通常是服务重启或后台线程中断导致；请点击任务历史里的“继续生成”，系统会跳过已落图，只处理未落图。"
            )
        elif not is_running and not result_exists and total and output_exists <= 0 and missing_outputs > 0:
            status["diagnostic_type"] = "ark_not_started_or_interrupted"
            status["diagnostic_message"] = (
                f"AI 生图任务没有继续运行：已创建 {total} 张任务，但后台没有运行记录，也没有落图结果文件。"
                "通常是任务刚启动时服务重启或后台线程中断导致；请点击任务历史里的“重启生成”重新启动这条任务。"
            )
        elif status.get("diagnostic_type") == "model_generation_not_started":
            status["diagnostic_message"] = "AI 生图任务已创建但还没有落图，可能尚未开始或中途断开。可点击任务历史里的“重启生成”，系统会重新启动这条任务。"
        elif status.get("diagnostic_type") == "imagegen_pressure_or_partial_generation":
            status["diagnostic_message"] = (
                f"AI 生图已生成 {status.get('output_exists', 0)}/{status.get('total', 0)} 张，"
                f"剩余 {status.get('missing_outputs', 0)} 张未落图。可继续等待或点击任务历史里的“继续生成”。"
            )
    return status


def _ark_result_error(package_path: Path) -> str:
    result_path = package_path.with_suffix(".ark_result.json")
    if not result_path.exists():
        return ""
    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return ""
    if not payload.get("ok", True):
        return str(payload.get("error") or payload.get("message") or "").strip()
    summary = payload.get("summary")
    if not isinstance(summary, dict):
        return ""
    failed = int(summary.get("failed") or 0)
    generated = int(summary.get("generated") or 0)
    if failed <= 0 or generated > 0:
        return ""
    failed_items = summary.get("failed_items")
    if isinstance(failed_items, list):
        for item in failed_items:
            if isinstance(item, dict) and str(item.get("error", "")).strip():
                return str(item.get("error", "")).strip()
    return f"AI 生图失败 {failed} 张"


def _ark_result_exists(package_path: Path) -> bool:
    return package_path.with_suffix(".ark_result.json").exists()


def _mark_stale_existing_outputs(package_path: Path, status: dict, created_at: str) -> dict:
    try:
        created_ts = datetime.fromisoformat(created_at).timestamp()
    except ValueError:
        return status
    rows = _read_jsonl(package_path)
    fresh_output_exists = 0
    stale_items: list[dict[str, str]] = []
    tolerance_seconds = 2
    for row in rows:
        output_path = Path(str(row.get("output_path", ""))).expanduser()
        if not output_path.exists():
            continue
        try:
            is_fresh = output_path.stat().st_mtime >= created_ts - tolerance_seconds
        except OSError:
            is_fresh = False
        if is_fresh:
            fresh_output_exists += 1
        else:
            stale_items.append(
                {
                    "product_name": str(row.get("product_name", "")),
                    "model_breed": str(row.get("model_breed", "")),
                    "scene_id": str(row.get("scene_id", "")),
                    "view": str(row.get("view", "")),
                    "output_path": str(output_path),
                }
            )
    total = int(status.get("total") or len(rows))
    current_output_exists = int(status.get("output_exists") or 0)
    if total and current_output_exists >= total and fresh_output_exists < total and stale_items:
        stale_count = current_output_exists - fresh_output_exists
        updated = dict(status)
        updated["output_exists"] = fresh_output_exists
        updated["fresh_output_exists"] = fresh_output_exists
        updated["stale_existing_outputs"] = stale_count
        updated["missing_outputs"] = max(0, total - fresh_output_exists)
        updated["imported"] = min(int(status.get("imported") or 0), fresh_output_exists)
        updated["pending_import"] = max(0, fresh_output_exists - int(updated["imported"]))
        updated["diagnostic_type"] = "stale_existing_outputs"
        updated["diagnostic_message"] = (
            f"任务清单里的 {stale_count} 张图片是任务创建前已经存在的旧图，本任务还没有真正落新图。"
            "请点击任务历史里的“继续生成”，系统会写入新的图片文件名，不覆盖旧图。"
        )
        updated["missing_items"] = stale_items[:30]
        return updated
    status["fresh_output_exists"] = fresh_output_exists
    status["stale_existing_outputs"] = max(0, current_output_exists - fresh_output_exists)
    return status


def _engine_for_imagegen_package(state: WebAppState, package_path: Path) -> str:
    task_dir = _imagegen_task_dir(state.config)
    if not task_dir.exists():
        return ""
    target = str(package_path.expanduser())
    for task_path in task_dir.glob("*.json"):
        try:
            record = json.loads(task_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if str(Path(str(record.get("package_path", ""))).expanduser()) == target:
            return str(record.get("engine", ""))
    return ""


def _start_ark_imagegen_background(
    state: WebAppState,
    package_path: Path,
    *,
    model: str,
    api_key: str | None = None,
    endpoint: str = "https://ark.cn-beijing.volces.com/api/v3/images/generations",
    size: str = "2048x2048",
    provider: str = "ark",
) -> dict:
    provider = _image_provider(provider)
    package_key = str(package_path.expanduser())
    config_path = state.config_path or Path("config/app.yaml")
    _load_local_env_if_needed(config_path.parent / ".env.local")
    effective_api_key = (api_key if api_key is not None else ("" if provider == "openai_official" else os.environ.get("ARK_API_KEY" if provider == "ark" else "OPENAI_API_KEY", ""))).strip()
    if not effective_api_key:
        result_path = package_path.with_suffix(".ark_result.json")
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(
            json.dumps({"ok": False, "error": "ARK_API_KEY is not set"}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return {"started": False, "already_running": False, "error": "当前账号尚未配置所选服务商的密钥，请先配置。"}
    result_path = package_path.with_suffix(".ark_result.json")
    if result_path.exists():
        result_path.unlink()
    with state.lock:
        if package_key in state.ark_running_packages:
            return {"started": False, "already_running": True, "message": "AI 生图任务已在后台运行。"}
        state.ark_cancel_requested.discard(package_key)
        state.ark_running_packages.add(package_key)
    _mark_imagegen_task_background_state(state, package_path, running=True, message="AI 生图后台任务正在运行；关闭浏览器页面不会影响生成。")

    owner_record = _imagegen_task_record_for_package(state, package_path) or {}
    account_scope = str(_imagegen_task_billing_user_id(owner_record) or "")

    def _worker() -> None:
        try:
            summary = state.service.generate_ark_images_from_package(
                state.config,
                package_path,
                model=model,
                api_key=effective_api_key,
                endpoint=endpoint,
                size=size,
                provider=provider,
                account_scope=account_scope,
                should_cancel=lambda: package_key in state.ark_cancel_requested,
            )
            status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, "ark"))
            result = {"ok": True, "summary": summary, "status": status}
        except Exception as exc:  # noqa: BLE001
            status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, "ark")) if package_path.exists() else {}
            result = {"ok": False, "error": str(exc), "status": status}
        finally:
            with state.lock:
                state.ark_running_packages.discard(package_key)
                state.ark_cancel_requested.discard(package_key)
            _mark_imagegen_task_background_state(state, package_path, running=False)
        try:
            result_path.parent.mkdir(parents=True, exist_ok=True)
            result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        finally:
            _close_platform_store_thread_connection(state.platform_store)

    Thread(target=_worker, name=f"ark-imagegen-{package_path.stem}", daemon=True).start()
    return {"started": True, "already_running": False, "message": "AI 生图后台生图已启动。"}


def _resume_interrupted_ark_tasks(state: WebAppState) -> dict:
    resumed = 0
    skipped = 0
    for record in _imagegen_task_records(state, scope="recent"):
        if not record.get("allow_auto_resume"):
            continue
        if str(record.get("engine", "")) != "ark":
            continue
        status = record.get("status", {}) if isinstance(record.get("status"), dict) else {}
        if status.get("cancelled") or status.get("cancel_requested"):
            continue
        package_path = Path(str(record.get("package_path", ""))).expanduser()
        if not package_path.exists():
            continue
        current_status = _status_for_imagegen_task(state, package_path, "ark", str(record.get("created_at", "")))
        if int(current_status.get("missing_outputs") or 0) <= 0:
            _mark_imagegen_task_background_state(state, package_path, running=False)
            skipped += 1
            continue
        current_status["diagnostic_type"] = "provider_result_uncertain"
        current_status["diagnostic_message"] = "服务曾在任务处理中断。为避免重复扣费，系统没有自动重发；请在消耗管理中追查。"
        record["allow_auto_resume"] = False
        record["status"] = _merge_imagegen_task_status(record.get("status", {}), current_status)
        task_path = _imagegen_task_dir(state.config) / f"{record.get('task_id', '')}.json"
        if task_path.exists():
            _write_json_file_atomic(task_path, record)
        skipped += 1
    return {"resumed": resumed, "skipped": skipped}


def _delete_imagegen_task_record(state: WebAppState, task_id: str) -> dict:
    task_id = task_id.strip()
    if not task_id:
        raise ValueError("taskId is required")
    task_dir = _imagegen_task_dir(state.config)
    task_path = task_dir / f"{task_id}.json"
    if not task_path.exists():
        raise FileNotFoundError(f"task not found: {task_id}")
    record = json.loads(task_path.read_text(encoding="utf-8"))
    record["hidden_from_task_list"] = True
    record["hidden_from_task_list_at"] = datetime.now().isoformat(timespec="seconds")
    _write_json_file_atomic(task_path, record)
    return {"task_id": task_id, "hidden_from_task_list": True, "deleted_package": False}


def _is_path_inside(path: Path, root: Path) -> bool:
    try:
        os.path.commonpath([str(path.resolve()), str(root.resolve())])
    except Exception:  # noqa: BLE001
        return False
    return os.path.commonpath([str(path.resolve()), str(root.resolve())]) == str(root.resolve())


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists() or not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(value, dict):
            rows.append(value)
    return rows


def _imagegen_task_output_files(record: dict) -> list[Path]:
    package_path = Path(str(record.get("package_path", ""))).expanduser()
    files: list[Path] = []
    seen: set[str] = set()
    for row in _read_jsonl(package_path):
        output_text = str(row.get("output_path", "")).strip()
        if not output_text:
            continue
        path = Path(output_text).expanduser()
        if not path.exists() or not path.is_file():
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        files.append(path)
    return files


def _imagegen_task_download_zip_path(state: WebAppState, record: dict) -> Path:
    task_id = _safe_storage_segment(record.get("task_id", ""), "imagegen-task")
    files = _imagegen_task_output_files(record)
    if not files:
        raise FileNotFoundError("没有可下载的出图文件")
    download_dir = state.config.log_root / "downloads"
    download_dir.mkdir(parents=True, exist_ok=True)
    zip_path = download_dir / f"{task_id}.zip"
    used_names: set[str] = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            arcname = path.name
            if arcname in used_names:
                arcname = f"{path.stem}-{len(used_names) + 1}{path.suffix}"
            used_names.add(arcname)
            archive.write(path, arcname)
    return zip_path


def _review_approved_download_zip_path(state: WebAppState, review: dict, job_ids: list[str]) -> Path:
    requested_ids = [job_id for job_id in job_ids if job_id]
    if not requested_ids:
        raise ValueError("jobIds is required")
    requested_order = {job_id: index for index, job_id in enumerate(requested_ids)}
    items = [
        item
        for item in review.get("items", [])
        if isinstance(item, dict)
        and str(item.get("job_id", "")) in requested_order
    ]
    items.sort(key=lambda item: requested_order[str(item.get("job_id", ""))])
    if not items:
        raise FileNotFoundError("没有可下载的选中图片")
    download_dir = state.config.log_root / "downloads"
    download_dir.mkdir(parents=True, exist_ok=True)
    zip_path = download_dir / f"review-approved-{int(time.time())}-{secrets.token_hex(6)}.zip"
    used_names: set[str] = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, item in enumerate(items, start=1):
            source_path = Path(str(item.get("output_path", ""))).expanduser()
            if not source_path.exists() or not source_path.is_file():
                continue
            product_name = _safe_storage_segment(item.get("product_name", ""), "未命名产品")
            model_name = _safe_storage_segment(item.get("model_breed") or item.get("model_label") or item.get("model_id"), "未命名模特")
            scene_name = _safe_storage_segment(item.get("scene_id", ""), "未命名场景")
            suffix = source_path.suffix or ".png"
            file_name = f"{product_name}+{model_name}+{scene_name}+{index:03d}{suffix}"
            arcname = f"{product_name}/{file_name}"
            if arcname in used_names:
                arcname = f"{product_name}/{Path(file_name).stem}-{len(used_names) + 1}{suffix}"
            used_names.add(arcname)
            archive.write(source_path, arcname)
    if not used_names:
        try:
            zip_path.unlink()
        except OSError:
            pass
        raise FileNotFoundError("没有可下载的选中图片文件")
    return zip_path


def _start_review_trash_cleanup_loop(
    log_root: Path,
    interval_seconds: int = 1800,
    *,
    config: AppConfig | None = None,
) -> Thread:
    def _loop() -> None:
        while True:
            time.sleep(max(60, int(interval_seconds)))
            try:
                purge_expired_review_trash(log_root)
            except Exception:  # noqa: BLE001
                pass
            if config is not None:
                try:
                    cleanup_temporary_user_files(config)
                except Exception:  # noqa: BLE001
                    pass

    thread = Thread(target=_loop, name="review-trash-cleanup", daemon=True)
    thread.start()
    return thread


def launch_web_app(config_path: Path, host: str = "127.0.0.1", port: int = 8765) -> None:  # pragma: no cover
    _load_local_env_if_needed(config_path.parent / ".env.local")
    config = load_config(config_path)
    ensure_solid_hard_light_scene_presets(config.scene_library_path)
    _daily_startup_cache_cleanup(config.log_root)
    purge_expired_review_trash(config.log_root)
    cleanup_temporary_user_files(config)
    state = WebAppState(config=config, config_path=config_path, platform_store=_initial_platform_store_from_env())
    handler = _make_handler(state)
    _resume_interrupted_ark_tasks(state)
    _start_review_trash_cleanup_loop(config.log_root, config=config)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Web UI running at http://{host}:{port}")
    server.serve_forever()


def _initial_platform_store_from_env():
    if not os.environ.get("PET_IMAGE_TOOL_DATABASE_URL", "").strip():
        return _initial_local_platform_store()
    if _server_account_mode_required() and not os.environ.get("PET_IMAGE_TOOL_SECRET_KEY", "").strip():
        raise RuntimeError("PET_IMAGE_TOOL_SECRET_KEY is required when PET_IMAGE_TOOL_ACCOUNT_MODE=required")
    if _server_account_mode_required():
        username = os.environ.get("PET_IMAGE_TOOL_ADMIN_USERNAME", "").strip()
        password = os.environ.get("PET_IMAGE_TOOL_ADMIN_PASSWORD", "")
        if not username or len(password) < 6:
            raise RuntimeError("PET_IMAGE_TOOL_ADMIN_USERNAME and PET_IMAGE_TOOL_ADMIN_PASSWORD are required when PET_IMAGE_TOOL_ACCOUNT_MODE=required")
        if os.environ.get("PET_IMAGE_TOOL_SECURE_COOKIES", "").strip() != "1":
            raise RuntimeError("PET_IMAGE_TOOL_SECURE_COOKIES=1 is required when PET_IMAGE_TOOL_ACCOUNT_MODE=required")
    connection = open_platform_connection()
    try:
        apply_schema(connection)
        _bootstrap_admin_from_env(connection)
        connection.commit()
    except Exception:
        rollback = getattr(connection, "rollback", None)
        if callable(rollback):
            rollback()
        close = getattr(connection, "close", None)
        if callable(close):
            close()
        raise
    return _ThreadLocalPostgresStore(open_platform_connection, initial_connection=connection)


def _initial_local_platform_store() -> _PlatformStore:
    store = _PlatformStore()
    _platform_store(WebAppState(config=None, platform_store=store))
    return store


def _bootstrap_admin_from_env(connection) -> None:
    username = os.environ.get("PET_IMAGE_TOOL_ADMIN_USERNAME", "").strip()
    password = os.environ.get("PET_IMAGE_TOOL_ADMIN_PASSWORD", "")
    if not username and not password:
        return
    if not username or len(password) < 6:
        raise RuntimeError("PET_IMAGE_TOOL_ADMIN_USERNAME and PET_IMAGE_TOOL_ADMIN_PASSWORD are required for admin bootstrap")
    try:
        AccountService(connection).create_admin(username, password)
    except ValueError as exc:
        if str(exc) != "USERNAME_ALREADY_EXISTS":
            raise


def _load_local_env_if_needed(env_path: Path) -> None:
    if os.environ.get("ARK_API_KEY"):
        return
    candidates = [env_path]
    if env_path.name == ".env.local":
        candidates.append(env_path.parent.parent / ".env.local")
    env_file = next((candidate for candidate in candidates if candidate.exists()), None)
    if env_file is None:
        return
    for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        name, value = line.split("=", 1)
        name = name.strip()
        if name != "ARK_API_KEY":
            continue
        os.environ[name] = value.strip().strip("'\"")
        break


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
            "selection_key": preset.model_id,
            "label": preset.label,
            "breed": preset.breed,
            "species": preset.species,
            "thumbnail": _media_url(thumbnail),
            "path": str(preset.root),
            "preset": True,
            "prompt": _model_prompt_for_display(preset.positive_prompt),
            "negative_prompt": _model_negative_for_display(preset.negative_prompt),
            "note": _model_note_for_display(preset.note),
            "front": _media_url(preset.view_images.get("front", preset.reference_image) if preset.view_images else preset.reference_image),
            "back": "",
            "side": "",
            "standing_front": "",
            "standing_side": "",
            "sitting_front": "",
            "sitting_side": "",
            "sitting_back": "",
        }
        manifest = preset.root / "manifest.json"
        if manifest.exists():
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            view_images = payload.get("view_images", {})
            for key in ["front", "back", "side", "standing_front", "standing_side", "sitting_front", "sitting_side", "sitting_back"]:
                if view_images.get(key):
                    item[key] = _media_url(preset.root / str(view_images.get(key)))
        items.append(item)
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir() or child.name.startswith(".") or child.name.startswith("._"):
            continue
        if child.name in {"dog", "cat", "_deleted_assets"}:
            continue
        if child in manifest_roots:
            continue
        normalized_breed = AssetRegistry._normalize_breed(child.name) or child.name
        species = AssetRegistry._infer_species(normalized_breed)
        images = [
            image
            for image in sorted(child.iterdir(), key=lambda item: item.name)
            if image.is_file() and image.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} and not image.name.startswith(".") and not image.name.startswith("._")
        ]
        if not images:
            continue
        front_override = AssetRegistry._legacy_model_front_override(child, images)
        selected_thumbnail = front_override or _cached_model_thumbnail(child, cache) or select_model_thumbnail(child)
        if selected_thumbnail is not None:
            updated_cache[child.name] = {"signature": _image_signature(child), "thumbnail": str(selected_thumbnail)}
        front_image = selected_thumbnail or images[0]
        back_image = _model_view_image(images, ("背面", "back"), ("侧面", "侧背", "side", "front", "正面"))
        side_image = _model_view_image(images, ("侧面", "侧背", "side"), ("背面", "back", "front", "正面"))
        display_label = AssetRegistry._display_model_label(child.name)
        prompt_payload = _prompt_payload_for(prompt_payloads, child.name, display_label, front_image.stem)
        items.append(
            {
                "id": child.name,
                "name": normalized_breed,
                "selection_key": child.name,
                "label": display_label,
                "breed": normalized_breed,
                "species": species,
                "thumbnail": _media_url(front_image),
                "path": str(child),
                "preset": False,
                "prompt": _model_prompt_for_display(str(prompt_payload.get("positive_prompt", ""))),
                "negative_prompt": _model_negative_for_display(str(prompt_payload.get("negative_prompt", ""))),
                "note": _model_note_for_display(str(prompt_payload.get("style_constraints", ""))),
                "front": _media_url(front_image),
                "back": _media_url(back_image) if back_image is not None else "",
                "side": _media_url(side_image) if side_image is not None else "",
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
                "preview": _media_url(preset.variants[0] if preset.variants else thumbnail),
                "path": str(preset.root),
                "preset": True,
                "prompt": preset.positive_prompt,
                "negative_prompt": preset.negative_prompt,
                "note": preset.note,
                "category": preset.category,
            }
        )
    for image in _image_files(root):
        if "_deleted_assets" in image.relative_to(root).parts:
            continue
        name = image.parent.name if image.stem.startswith("background") and image.parent != root else image.stem
        if name in manifest_scene_ids or image.parent.name in manifest_scene_ids:
            continue
        prompt_payload = _prompt_payload_for(prompt_payloads, name, image.stem)
        items.append(
            {
                "id": name,
                "name": name,
                "label": name,
                "thumbnail": _media_url(image),
                "preview": _media_url(image),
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


def _model_view_image(images: list[Path], include_tokens: tuple[str, ...], exclude_tokens: tuple[str, ...] = ()) -> Path | None:
    for image in images:
        name = image.name.lower()
        if any(token.lower() in name for token in include_tokens) and not any(token.lower() in name for token in exclude_tokens):
            return image
    for image in images:
        name = image.name.lower()
        if any(token.lower() in name for token in include_tokens):
            return image
    return None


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
        [
            path
            for path in root.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and not _is_hidden_storage_path(path.relative_to(root))
        ],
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


def _infer_subject_named_views(images: list[Path]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    model_tokens = ("真狗", "模特", "狗狗", "穿着", "实拍", "model", "worn")
    product_tokens = ("架子", "货架", "平铺", "产品", "商品", "吊挂", "product", "rack")
    for image in images:
        name = image.stem.lower()
        has_model_token = any(token.lower() in name for token in model_tokens)
        has_product_token = any(token.lower() in name for token in product_tokens)
        if not has_model_token or has_product_token:
            continue
        view = ""
        if "正面" in image.stem or "front" in name:
            view = "front"
        elif "侧面" in image.stem or "side" in name:
            view = "side"
        elif "背面" in image.stem or "反面" in image.stem or "back" in name:
            view = "back"
        if not view:
            continue

        key = f"model_{view}"
        result.setdefault(key, image)
    return result if all(key in result for key in REQUIRED_VIEWS) else {}


def _infer_raw_views(
    images: list[Path],
    classifier=None,
    use_subject_pair_classifier: bool = False,
) -> tuple[dict[str, Path], str, str]:
    buckets = {
        "front": sorted([image for image in images if "正面" in image.name], key=lambda item: item.name),
        "back": sorted([image for image in images if "背面" in image.name], key=lambda item: item.name),
        "side": sorted([image for image in images if "侧面" in image.name], key=lambda item: item.name),
    }
    result = {}
    source_mode = "inferred_raw"
    recognition_error = ""
    subjects = {}
    if use_subject_pair_classifier and all(len(pair) >= 2 for pair in buckets.values()):
        try:
            report = (classifier or _default_visual_classifier()).classify_bundle(images)
            subjects = report.get("subjects", {})
        except Exception as exc:  # noqa: BLE001
            recognition_error = f"主体识别失败: {exc}，请手动检查三组参考图"
    for view, pair in buckets.items():
        if len(pair) == 1:
            result[f"model_{view}"] = pair[0]
            continue
        if len(pair) < 2:
            continue
        assigned = _assign_named_pair_by_subject(pair, subjects) if subjects else None
        if assigned is not None:
            result[f"product_{view}"] = assigned["product"]
            result[f"model_{view}"] = assigned["model"]
            source_mode = "inferred_subject_ai"
        elif use_subject_pair_classifier:
            recognition_error = recognition_error or "主体识别无法区分真狗和架子，请手动检查三组参考图"
            continue
        else:
            result[f"product_{view}"] = pair[0]
            result[f"model_{view}"] = pair[1]
    if result:
        return result, source_mode, recognition_error
    numbered_pair = _infer_numbered_product_model_triplets(images)
    if numbered_pair:
        return numbered_pair, "inferred_raw", recognition_error
    return result, source_mode, recognition_error


def _assign_named_pair_by_subject(pair: list[Path], subjects: dict[str, dict]) -> dict[str, Path] | None:
    if len(pair) != 2:
        return None
    by_subject: dict[str, Path] = {}
    for image in pair:
        item = subjects.get(str(image), {})
        if _visual_item_low_confidence(item):
            return None
        subject = item.get("subject")
        if subject in {"product", "model"} and subject not in by_subject:
            by_subject[subject] = image
    if set(by_subject) != {"product", "model"}:
        return None
    return by_subject


def _infer_numbered_product_model_triplets(images: list[Path]) -> dict[str, Path]:
    if len(images) not in {3, 6}:
        return {}
    numbered: list[tuple[int, Path]] = []
    for image in images:
        match = re.search(r"(\d+)(?=\D*$)", image.stem)
        if match is None:
            return {}
        numbered.append((int(match.group(1)), image))
    ordered = sorted(numbered, key=lambda item: item[0])
    if len(ordered) == 3:
        back, side, front = [image for _, image in ordered]
        return {
            "model_front": front,
            "model_back": back,
            "model_side": side,
        }
    first = ordered[:3]
    second = ordered[3:]
    if not _is_consecutive_number_run(first) or not _is_consecutive_number_run(second):
        return {}

    product_back, product_side, product_front = [image for _, image in first]
    model_back, model_side, model_front = [image for _, image in second]
    return {
        "product_front": product_front,
        "product_back": product_back,
        "product_side": product_side,
        "model_front": model_front,
        "model_back": model_back,
        "model_side": model_side,
    }


def _is_consecutive_number_run(items: list[tuple[int, Path]]) -> bool:
    numbers = [number for number, _ in items]
    return len(numbers) == 3 and numbers[1] == numbers[0] + 1 and numbers[2] == numbers[1] + 1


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
            if _visual_item_low_confidence(item):
                return {}, f"视觉识别置信度不足: {image.name}，请用三组参考图手动检查"
            by_subject[subject].append((image, item))

        candidates = by_subject["model"] or by_subject["product"]
        if len(candidates) != 3:
            return {}, "视觉识别需要真狗正面、侧面、背面 3 张图，请人工检查素材"

        grouped = {}
        model_assigned = _assign_views_by_scores(candidates)
        for view, image in model_assigned.items():
            grouped[f"model_{view}"] = image

        missing = [key for key in REQUIRED_VIEWS if key not in grouped]
        if missing:
            return {}, f"视觉识别缺少: {', '.join(missing)}"
        return grouped, ""
    except Exception as exc:  # noqa: BLE001
        return {}, f"视觉识别失败: {exc}"


def _default_visual_classifier():
    from .view_classifier import CLIPViewClassifier

    return CLIPViewClassifier()


def _visual_item_low_confidence(item: dict) -> bool:
    if item.get("decision_source") == "stub_visual":
        return False
    subject_score = float(item.get("subject_score", 0.0))
    view_scores = item.get("view_scores") or {}
    view_score = max((float(score) for score in view_scores.values()), default=float(item.get("score", 0.0)))
    return subject_score < 0.5 or view_score < 0.45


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


def _assign_product_views_by_model_anchors(
    product_items: list[tuple[Path, dict]],
    model_items: list[tuple[Path, dict]],
    model_assigned: dict[str, Path],
) -> dict[str, Path]:
    if not all((item.get("feature_scores") or {}) for _, item in product_items + model_items):
        return _assign_views_by_scores(product_items)

    model_by_path = {path: item for path, item in model_items}
    model_by_view = {view: model_by_path[path] for view, path in model_assigned.items() if path in model_by_path}
    if set(model_by_view) != {"front", "back", "side"}:
        return _assign_views_by_scores(product_items)

    views = ["front", "back", "side"]
    best_score = float("-inf")
    best_mapping: dict[str, Path] = {}
    for ordered_views in permutations(views):
        score = 0.0
        mapping: dict[str, Path] = {}
        for (product_image, product_item), view in zip(product_items, ordered_views, strict=True):
            score += _anchor_match_score(product_item, model_by_view[view], view)
            mapping[view] = product_image
        if score > best_score:
            best_score = score
            best_mapping = mapping
    return best_mapping


def _anchor_match_score(product_item: dict, model_item: dict, view: str) -> float:
    product_features = product_item.get("feature_scores") or {}
    model_features = model_item.get("feature_scores") or {}
    feature_score = 0.0
    for feature in set(product_features) | set(model_features):
        feature_score += float(product_features.get(feature, 0.0)) * float(model_features.get(feature, 0.0))

    product_view_scores = product_item.get("view_scores") or {}
    model_view_scores = model_item.get("view_scores") or {}
    view_score = float(product_view_scores.get(view, 0.0)) * 0.25 + float(model_view_scores.get(view, 0.0)) * 0.1
    return feature_score + view_score


def _copy_as_png(source: Path, destination: Path) -> None:
    if source.suffix.lower() == ".png":
        shutil.copyfile(source, destination)
        return
    with Image.open(source) as image:
        image.convert("RGB").save(destination)


def _media_url(path: Path) -> str:
    return f"/media?path={quote(str(path))}"


def _is_allowed_media_path(config: AppConfig, path: Path) -> bool:
    try:
        resolved_path = path.expanduser().resolve()
    except OSError:
        return False
    product_root_text = str(_load_web_ui_preferences(config).get("product_root", "")).strip()
    allowed_roots = [
        config.model_library_path,
        config.scene_library_path,
        config.output_root,
        config.log_root,
        config.log_root.parent / "web_prepared_inputs",
        _product_uploads_root(config),
    ]
    if product_root_text:
        allowed_roots.append(Path(product_root_text).expanduser())
    for root in allowed_roots:
        try:
            resolved_root = root.expanduser().resolve()
        except OSError:
            continue
        if resolved_path == resolved_root or resolved_root in resolved_path.parents:
            return True
    return False


def _imagegen_task_record_for_media_path(state: WebAppState, path: Path) -> dict | None:
    try:
        target = str(path.expanduser().resolve())
    except OSError:
        return None
    task_dir = _imagegen_task_dir(state.config)
    if not task_dir.exists():
        return None
    for task_path in task_dir.glob("*.json"):
        record = _read_imagegen_task_record(task_path)
        if not record:
            continue
        package_path_text = str(record.get("package_path", "")).strip()
        if not package_path_text:
            continue
        package_path = Path(package_path_text).expanduser()
        try:
            if str(package_path.resolve()) == target:
                return record
        except OSError:
            pass
        for row in _read_jsonl(package_path):
            output_path_text = str(row.get("output_path", "")).strip()
            if not output_path_text:
                continue
            try:
                if str(Path(output_path_text).expanduser().resolve()) == target:
                    return record
            except OSError:
                continue
    return None


def _delivery_report_payload(report, package_root: Path) -> dict:
    payload = {
        "passed": report.passed,
        "item_count": report.item_count,
        "file_count": report.file_count,
        "issues": report.issues,
        "warnings": report.warnings,
        "contact_sheet": "",
        "qa_sheet": "",
        "items": [],
    }
    manifest_path = package_root / "manifest.json"
    if not manifest_path.exists():
        return payload
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        payload["warnings"] = [*payload["warnings"], "DELIVERY_MANIFEST_READ_FAILED"]
        return payload
    payload["contact_sheet"] = str(manifest.get("contact_sheet", ""))
    payload["qa_sheet"] = str(manifest.get("qa_sheet", ""))
    payload["items"] = [
        {
            "product_name": str(item.get("product_name", "")),
            "model_breed": str(item.get("model_breed", "")),
            "scene_id": str(item.get("scene_id", "")),
            "model_view": str(item.get("model_view", "")),
            "product_anchor_view": str(item.get("product_anchor_view", "")),
            "delivery_path": str(item.get("delivery_path", "")),
            "width": int(item.get("width") or 0),
            "height": int(item.get("height") or 0),
        }
        for item in manifest.get("items", [])
        if isinstance(item, dict)
    ]
    return payload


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

    upload_root_resolved = upload_root.resolve()
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename:
            safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "upload")).strip("_")[:40] or "upload"
            raw_suffix = Path(str(filename or "")).suffix.lower()
            suffix = raw_suffix if re.fullmatch(r"\.[a-z0-9]{1,10}", raw_suffix) else ".png"
            fd, temp_name = tempfile.mkstemp(prefix=f"{safe_prefix}-", suffix=suffix, dir=upload_root_resolved)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(payload)
                target = Path(temp_name).resolve()
                if not _is_path_inside(target, upload_root_resolved):
                    raise ValueError("INVALID_UPLOAD_TARGET")
            except Exception:
                Path(temp_name).unlink(missing_ok=True)
                raise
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
    if PipelineService._backfill_review_manifest_payload(payload):
        payload["summary"] = PipelineService._review_summary(payload.get("items", []))
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    payload = _enrich_review_payload_with_task_metadata(config, payload)
    return {
        "manifest_path": str(manifest_path),
        "summary": payload.get("summary", {}),
        "items": payload.get("items", []),
    }


def _enrich_review_payload_with_task_metadata(config: AppConfig, payload: dict) -> dict:
    task_dir = _imagegen_task_dir(config)
    if not task_dir.exists():
        return payload
    output_to_task: dict[str, dict] = {}
    for task_path in sorted(task_dir.glob("*.json"), reverse=True):
        try:
            task = json.loads(task_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        package_path_text = str(task.get("package_path", "")).strip()
        if not package_path_text:
            continue
        package_path = Path(package_path_text).expanduser()
        if not package_path.exists() or not package_path.is_file():
            continue
        for row in _read_jsonl(package_path):
            output_path = str(Path(str(row.get("output_path", ""))).expanduser())
            if not output_path:
                continue
            output_to_task[output_path] = {
                "generation_task_id": str(task.get("task_id", "")),
                "generation_task_created_at": str(task.get("created_at", "")),
                "generation_task_engine": str(task.get("engine", "")),
                "generation_provider": task.get("provider", "ark"),
                "generation_model": str(task.get("generation_model") or _generation_model_label(task)),
                "generation_package_path": str(package_path),
            }
    for item in payload.get("items", []):
        if not isinstance(item, dict):
            continue
        task_meta = output_to_task.get(str(Path(str(item.get("output_path", ""))).expanduser()))
        if not task_meta:
            continue
        for key, value in task_meta.items():
            item.setdefault(key, value)
    return payload


def _generation_model_label(task: dict) -> str:
    engine = str(task.get("engine", "")).strip()
    if engine == "ark":
        return "AI"
    if engine == "manual":
        return "历史任务"
    return engine or str(task.get("generation_engine", "")) or "-"


def _normalize_static_content(filename: str, content: str) -> str:
    if filename not in {"index.html", "app.js"}:
        return content
    ai_imagegen = "AI 生图"
    imagegen = "Image" + "Gen"
    seedream_model = "Seedream " + "模型"
    image2_model = "Image2 " + "模型"
    replacements = {
        seedream_model + "可直接出图，" + image2_model + "生成清单后回 Codex 输入“按清单出图”。": ai_imagegen + "可直接在网页生成图片。",
        "网页负责选择素材；" + seedream_model + "可直接出图，" + image2_model + "生成清单后回 Codex 输入“按清单出图”。": "网页负责选择素材；" + ai_imagegen + "可直接在网页生成图片。",
        seedream_model + "出图": ai_imagegen,
        image2_model + "清单": ai_imagegen,
        ">Seedream<": ">" + ai_imagegen + "<",
        "Seedream API Key 未配置": "AI 生图密钥未配置",
        seedream_model + "已就位": ai_imagegen + "已就位",
        seedream_model + " 生图中": ai_imagegen + "中",
        "Seedream 生图中": ai_imagegen + "中",
        seedream_model + " 任务": ai_imagegen + "任务",
        "Seedream 任务": ai_imagegen + "任务",
        seedream_model + " 后台": ai_imagegen + "后台",
        "Seedream 后台": ai_imagegen + "后台",
        seedream_model + " 已生成": ai_imagegen + "已生成",
        "Seedream 已生成": ai_imagegen + "已生成",
        seedream_model + " 生图": ai_imagegen,
        "Seedream 生图": ai_imagegen,
        seedream_model + "已开始执行": ai_imagegen + "已开始执行",
        "Seedream 已开始执行": ai_imagegen + "已开始执行",
        seedream_model + " 重出": "AI 重出",
        "Seedream 重出": "AI 重出",
        "Seedream 出图未开始": ai_imagegen + "未开始",
        "Seedream 出图清单已生成": ai_imagegen + "任务已生成",
        "Seedream 清单已生成": ai_imagegen + "任务已生成",
        "Seedream 出图": ai_imagegen,
        seedream_model: ai_imagegen,
        "Image2 清单": ai_imagegen + "任务",
        "Image2 重出": "AI 重出",
        image2_model: ai_imagegen,
    }
    for old, new in replacements.items():
        content = content.replace(old, new)
    content = re.sub(r"(AI\s+)+生图", ai_imagegen, content)
    content = re.sub(r"AI 生图\s+生图", ai_imagegen, content)
    content = re.sub(r"(?:ImageGen\s+)+ImageGen", ai_imagegen, content)
    content = content.replace(imagegen + " 清单（Image2）已生成", ai_imagegen + "任务已生成")
    content = content.replace("生成 " + imagegen + " 清单（Image2）", ai_imagegen)
    content = content.replace("正在准备 " + imagegen + " 清单（Image2）", "正在准备" + ai_imagegen + "任务")
    content = content.replace("正在生成 " + imagegen + " Image2 重出清单", "正在生成 AI 重出任务")
    content = content.replace(imagegen + " Image2 重出清单", "AI 重出任务")
    content = content.replace(imagegen + " Image2 重出", "AI 重出")
    content = content.replace(imagegen + " 清单", ai_imagegen + "任务")
    content = content.replace(imagegen + " Image2", ai_imagegen)
    return content


def _choose_directory_with_macos_dialog(prompt: str, current_path: Path, timeout_seconds: float = 20.0) -> str:
    clean_prompt = prompt.strip() or "选择文件夹"
    prompt_literal = json.dumps(clean_prompt, ensure_ascii=False)
    choose_command = f"POSIX path of (choose folder with prompt {prompt_literal})"
    if current_path.exists() and current_path.is_dir():
        current_path_literal = json.dumps(str(current_path), ensure_ascii=False)
        choose_command = (
            "POSIX path of (choose folder "
            f"with prompt {prompt_literal} "
            f"default location POSIX file {current_path_literal})"
        )
    script = [
        'tell application "Finder" to activate',
        choose_command,
    ]
    try:
        result = subprocess.run(
            ["osascript", *sum([["-e", line] for line in script], [])],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("文件夹选择窗口没有正常弹出或未及时响应，请先手动复制文件夹路径到输入框。") from exc
    return result.stdout.strip()


def _is_macos_dialog_cancel(exc: subprocess.CalledProcessError) -> bool:
    error_text = f"{exc.stderr or ''}\n{exc.stdout or ''}"
    return "User canceled" in error_text or "用户已取消" in error_text or "(-128)" in error_text


class _PlatformStore(dict):
    def __getattr__(self, name: str):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name: str, value) -> None:
        self[name] = value


class _ThreadLocalPostgresStore:
    """Give every request or background thread its own database transaction."""

    def __init__(
        self,
        connection_factory: Callable[[], object],
        *,
        initial_connection: object | None = None,
    ) -> None:
        self._connection_factory = connection_factory
        self._local = local()
        if initial_connection is not None:
            self._local.connection = initial_connection

    def current_connection(self):
        connection = getattr(self._local, "connection", None)
        if connection is None or bool(getattr(connection, "closed", False)):
            connection = self._connection_factory()
            self._local.connection = connection
        return connection

    def __getattr__(self, name: str):
        return getattr(self.current_connection(), name)

    def close_current_connection(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            return
        try:
            rollback = getattr(connection, "rollback", None)
            if callable(rollback):
                rollback()
        finally:
            close = getattr(connection, "close", None)
            if callable(close):
                close()
            del self._local.connection


def _close_platform_store_thread_connection(store) -> None:
    if isinstance(store, _ThreadLocalPostgresStore):
        store.close_current_connection()


def _platform_store(state: WebAppState):
    if hasattr(state.platform_store, "execute"):
        return state.platform_store
    if not isinstance(state.platform_store, _PlatformStore):
        initial = state.platform_store if isinstance(state.platform_store, dict) else {}
        state.platform_store = _PlatformStore(initial)
    store = state.platform_store
    state.platform_store.setdefault("users", {})
    state.platform_store.setdefault("sessions", {})
    state.platform_store.setdefault("next_user_id", 1)
    store.setdefault("balances", {})
    store.setdefault("ledger", [])
    store.setdefault("account_ark_keys", {})
    store.setdefault("price_cents", 0)
    return store


def _local_account_store_has_users(state: WebAppState) -> bool:
    store = _platform_store(state)
    if hasattr(store, "execute"):
        return False
    users = getattr(store, "users", None)
    return isinstance(users, dict) and bool(users)


def _local_user_by_username(store, username: str) -> dict | None:
    users = getattr(store, "users", store.get("users", {}) if isinstance(store, dict) else {})
    if not isinstance(users, dict):
        return None
    direct = users.get(username)
    if isinstance(direct, dict):
        return direct
    for user in users.values():
        if isinstance(user, dict) and str(user.get("username", "")) == username:
            return user
    return None


def _local_user_by_id(store, user_id: int | str | None) -> dict | None:
    if user_id is None:
        return None
    users = getattr(store, "users", store.get("users", {}) if isinstance(store, dict) else {})
    if not isinstance(users, dict):
        return None
    direct = users.get(user_id)
    if isinstance(direct, dict):
        return direct
    try:
        target_id = int(user_id)
    except (TypeError, ValueError):
        return None
    for user in users.values():
        if isinstance(user, dict):
            try:
                if int(user.get("id")) == target_id:
                    return user
            except (TypeError, ValueError):
                continue
    return None


def _generation_plan_billing_snapshot(store, plan_id: int, user_id: int) -> dict[str, int]:
    plans = getattr(store, "plans", None)
    if isinstance(plans, dict):
        plan = plans.get(plan_id)
        if plan is None:
            return {}
        if isinstance(plan, dict):
            return {
                "unit_price_cents": int(plan.get("unit_price_cents") or 0),
                "reserved_amount_cents": int(plan.get("reserved_amount_cents") or 0),
            }
        return {
            "unit_price_cents": int(getattr(plan, "unit_price_cents", 0) or 0),
            "reserved_amount_cents": int(getattr(plan, "reserved_amount_cents", 0) or 0),
        }
    if hasattr(store, "execute"):
        row = store.execute(
            """
            SELECT status, estimated_image_count, unit_price_cents, reserved_amount_cents
            FROM generation_plans
            WHERE id = %s
              AND (%s IS NULL OR user_id = %s)
            FOR UPDATE
            """,
            (plan_id, user_id, user_id),
        ).fetchone()
        if row is None:
            return {}
        return {
            "unit_price_cents": int(row.get("unit_price_cents") or 0),
            "reserved_amount_cents": int(row.get("reserved_amount_cents") or 0),
        }
    return {}


def _platform_balance_cents(store, user_id: int) -> int:
    if hasattr(store, "execute"):
        row = store.execute(
            "SELECT balance_cents FROM account_balances WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        _rollback_platform_store(store)
        return int(row["balance_cents"]) if row else 0
    return int(store.balances.get(user_id, 0))


def _commit_platform_store(store) -> None:
    commit = getattr(store, "commit", None)
    if callable(commit):
        commit()


def _rollback_platform_store(store) -> None:
    rollback = getattr(store, "rollback", None)
    if callable(rollback):
        rollback()


def _payload_text_list(payload: dict, key: str) -> list[str]:
    value = payload.get(key, [])
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if str(value).strip():
        return [str(value).strip()]
    return []


def _estimate_generation_inputs(payload: dict, *, product_root: Path | None = None, package_path: Path | None = None) -> dict:
    package_rows = _read_jsonl(package_path) if package_path is not None and package_path.exists() else []
    if package_path is not None and package_path.exists():
        product_names = sorted(
            {
                str(row.get("product_name", "")).strip()
                for row in package_rows
                if str(row.get("product_name", "")).strip()
            }
        )
        model_names = sorted(
            {
                str(row.get("model_breed", "") or row.get("model_name", "")).strip()
                for row in package_rows
                if str(row.get("model_breed", "") or row.get("model_name", "")).strip()
            }
        )
        scene_names = sorted(
            {
                str(row.get("scene_id", "") or row.get("scene_name", "")).strip()
                for row in package_rows
                if str(row.get("scene_id", "") or row.get("scene_name", "")).strip()
            }
        )
        return {
            "product_names": product_names,
            "model_names": model_names,
            "scene_names": scene_names,
            "estimated_image_count": len(package_rows),
        }

    product_names = _payload_text_list(payload, "selectedProducts") or _payload_text_list(payload, "products")
    if not product_names and product_root is not None and product_root.exists():
        product_names = [path.name for path in sorted(product_root.iterdir(), key=lambda item: item.name) if path.is_dir()]

    model_names = _payload_text_list(payload, "models")
    single_model = str(payload.get("model", "")).strip()
    if single_model and single_model not in model_names:
        model_names.insert(0, single_model)
    scene_names = _payload_text_list(payload, "scenes")
    view_names = _payload_output_views(payload)
    estimated_image_count = len(product_names) * len(model_names) * len(scene_names) * len(view_names)
    return {
        "product_names": product_names,
        "model_names": model_names,
        "scene_names": scene_names,
        "estimated_image_count": estimated_image_count,
    }


def _generation_record_inputs(payload: dict, *, product_root: Path | None = None, package_path: Path | None = None) -> list[dict[str, str]]:
    package_rows = _read_jsonl(package_path) if package_path is not None and package_path.exists() else []
    if package_path is not None and package_path.exists():
        return [
            {
                "product_name": str(row.get("product_name", "")).strip(),
                "style_name": str(row.get("style_name", "") or row.get("style", "")).strip(),
                "model_name": str(row.get("model_breed", "") or row.get("model_name", "")).strip(),
                "scene_name": str(row.get("scene_id", "") or row.get("scene_name", "")).strip(),
                "view": str(row.get("view", "")).strip(),
                "output_path": str(row.get("output_path", "")).strip(),
            }
            for row in package_rows
        ]

    inputs = _estimate_generation_inputs(payload, product_root=product_root, package_path=package_path)
    return [
        {
            "product_name": product_name,
            "style_name": "",
            "model_name": model_name,
            "scene_name": scene_name,
            "view": view,
            "output_path": "",
        }
        for product_name in inputs["product_names"]
        for model_name in inputs["model_names"]
        for scene_name in inputs["scene_names"]
        for view in _payload_output_views(payload)
    ]


def _payload_output_views(payload: dict) -> list[str]:
    values = _payload_text_list(payload, "views") or list(OUTPUT_VIEW_LABELS)
    normalized: list[str] = []
    for value in values:
        key = str(value).strip().lower()
        if key in OUTPUT_VIEW_LABELS and key not in normalized:
            normalized.append(key)
    return normalized or list(OUTPUT_VIEW_LABELS)


def _ark_api_key_available(state: WebAppState) -> bool:
    config_path = state.config_path or Path("config/app.yaml")
    _load_local_env_if_needed(config_path.parent / ".env.local")
    return bool(os.environ.get("ARK_API_KEY", "").strip())


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def _verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith("$2"):
        return verify_platform_password(password, password_hash)
    if "$" not in password_hash:
        return False
    salt, expected = password_hash.split("$", 1)
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(actual, expected)


def _operator_accounts_path() -> Path | None:
    value = os.environ.get("PET_IMAGE_TOOL_OPERATOR_ACCOUNTS_PATH", "").strip()
    return Path(value) if value else None


def _create_workbench_handoff_token(payload: dict, secret: str, now: int | None = None) -> str:
    payload = {
        "username": str(payload.get("username", "")).strip(),
        "role": str(payload.get("role", "")).strip() or "user",
        "modules": sorted(_normalized_operator_modules(payload.get("modules", []), payload.get("role", "user"))),
        "exp": int(payload.get("exp") or ((now if now is not None else int(time.time())) + 60)),
        "nonce": str(payload.get("nonce") or secrets.token_urlsafe(12)),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    signature = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


_HANDOFF_NONCE_LOCK = Lock()
_CONSUMED_HANDOFF_NONCES: dict[str, int] = {}


def _max_images_per_batch() -> int:
    raw = os.environ.get("PET_IMAGE_MAX_PER_BATCH", "200").strip()
    try:
        return max(1, int(raw or 200))
    except ValueError:
        return 200


def _consume_handoff_nonce(replay_key: str, exp: int) -> bool:
    now = int(time.time())
    with _HANDOFF_NONCE_LOCK:
        stale = [key for key, expires_at in _CONSUMED_HANDOFF_NONCES.items() if expires_at < now]
        for key in stale:
            _CONSUMED_HANDOFF_NONCES.pop(key, None)
        if replay_key in _CONSUMED_HANDOFF_NONCES:
            return False
        _CONSUMED_HANDOFF_NONCES[replay_key] = exp
        return True


def _workbench_handoff_payload(token: str, *, consume: bool = True) -> dict | None:
    secret = os.environ.get("PETCIRCLE_AI_HANDOFF_SECRET", "").strip()
    if not secret or "." not in token:
        return None
    encoded, signature = token.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    exp = int(payload.get("exp") or 0)
    if exp < int(time.time()):
        return None
    username = str(payload.get("username", "")).strip()
    if not username or "ai" not in _normalized_operator_modules(payload.get("modules", []), payload.get("role", "")):
        return None
    if consume:
        replay_key = str(payload.get("nonce") or payload.get("jti") or hashlib.sha256(token.encode("utf-8")).hexdigest())
        if not _consume_handoff_nonce(replay_key, exp):
            return None
    return payload


def _normalized_operator_modules(values, role="user") -> set[str]:
    valid = {"cross_border", "production", "ai", "upload", "system_admin"}
    if isinstance(values, str):
        values = values.split(",")
    modules = {str(value).strip().lower() for value in values or []} & valid
    if modules:
        return modules
    return valid if str(role).strip() == "admin" else {"cross_border"}


def _operator_account_for_username(username: str) -> dict | None:
    path = _operator_accounts_path()
    username = username.strip()
    if path is None or not username:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    for account in payload.get("accounts", []):
        if not isinstance(account, dict):
            continue
        names = {str(account.get("username", "")).strip(), str(account.get("owner", "")).strip()}
        if username in names and account.get("enabled") is not False:
            return account
    return None


def _operator_account_public_payload(account: dict, fallback_role: str = "") -> dict:
    username = str(account.get("username") or account.get("owner") or "").strip()
    role_text = str(account.get("role") or fallback_role or "").strip()
    modules = _normalized_operator_modules(account.get("modules", []), role_text)
    role = "admin" if "system_admin" in modules else "user"
    return {"username": username, "role": role, "status": "active", "modules": sorted(modules)}


def _operator_account_login_result(username: str, password: str) -> tuple[bool, dict | None]:
    username = username.strip()
    if _operator_accounts_path() is None or not username:
        return False, None
    account = _operator_account_for_username(username)
    if account is None:
        return False, None
    salt = str(account.get("password_salt", "")).strip()
    expected = str(account.get("password_hash", "")).strip()
    if not salt or not expected:
        return True, None
    if expected.startswith("pbkdf2_sha256$"):
        try:
            _prefix, iter_text, key_b64 = expected.split("$", 2)
            iterations = int(iter_text)
            expected_bytes = base64.b64decode(key_b64, validate=True)
            actual_bytes = hashlib.pbkdf2_hmac(
                "sha256",
                str(password or "").encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
                dklen=len(expected_bytes),
            )
            if not hmac.compare_digest(actual_bytes, expected_bytes):
                return True, None
        except Exception:
            return True, None
    else:
        actual = hashlib.sha256(f"{salt}:{password or ''}".encode("utf-8")).hexdigest()
        if not hmac.compare_digest(actual, expected):
            return True, None
    return True, _operator_account_public_payload(account)


def _ensure_local_operator_user(store, operator_account: dict) -> dict:
    username = str(operator_account["username"]).strip()
    role = str(operator_account.get("role") or "user")
    user = _local_user_by_username(store, username)
    if user is None:
        user_id = int(store["next_user_id"])
        store["next_user_id"] = user_id + 1
        admin_ids = [int(item["id"]) for item in store["users"].values() if item.get("role") == "admin"]
        parent_user_id = None if role == "admin" else min(admin_ids) if admin_ids else None
        user = {
            "id": user_id,
            "username": username,
            "password_hash": _hash_password(secrets.token_urlsafe(24)),
            "role": role,
            "status": "active",
            "parent_user_id": parent_user_id,
        }
        store["users"][username] = user
    else:
        user["role"] = role
    store["balances"][int(user["id"])] = int(store["balances"].get(int(user["id"]), 0))
    return user


def _ensure_postgres_operator_user(store, operator_account: dict) -> dict:
    username = str(operator_account["username"]).strip()
    role = str(operator_account.get("role") or "user")
    existing = store.execute(
        "SELECT id, username, password_hash, role, status, parent_user_id FROM users WHERE username = %s",
        (username,),
    ).fetchone()
    if existing:
        row = store.execute(
            """
            UPDATE users
            SET role = %s
            WHERE id = %s
            RETURNING id, username, password_hash, role, status, parent_user_id
            """,
            (role, int(existing["id"])),
        ).fetchone()
    else:
        parent_user_id = None
        if role != "admin":
            admin = store.execute("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1", ()).fetchone()
            parent_user_id = int(admin["id"]) if admin else None
        row = store.execute(
            """
            INSERT INTO users (username, password_hash, role, status, parent_user_id)
            VALUES (%s, %s, %s, 'active', %s)
            RETURNING id, username, password_hash, role, status, parent_user_id
            """,
            (username, _hash_password(secrets.token_urlsafe(24)), role, parent_user_id),
        ).fetchone()
    store.execute(
        "INSERT INTO account_balances (user_id, balance_cents) VALUES (%s, 0) ON CONFLICT (user_id) DO NOTHING",
        (int(row["id"]),),
    )
    return row


def _session_cookie_value(session_id: str, *, clear: bool = False) -> str:
    value = f"pet_session={_signed_session_cookie_value(session_id)}; Path=/; HttpOnly; SameSite=Lax"
    if clear:
        value = "pet_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax"
    if os.environ.get("PET_IMAGE_TOOL_SECURE_COOKIES", "").strip() == "1":
        value = f"{value}; Secure"
    return value


def _session_cookie_signer() -> URLSafeSerializer | None:
    secret_key = os.environ.get("PET_IMAGE_TOOL_SECRET_KEY", "").strip()
    if not secret_key:
        return None
    return URLSafeSerializer(secret_key, salt="pet-image-tool-session")


def _signed_session_cookie_value(session_id: str) -> str:
    signer = _session_cookie_signer()
    if signer is None or not session_id:
        return session_id
    return signer.dumps(session_id)


def _session_id_from_cookie_value(value: str) -> str:
    signer = _session_cookie_signer()
    if signer is None:
        return value
    try:
        loaded = signer.loads(value)
    except BadSignature:
        return ""
    return str(loaded)


def _server_account_mode_required() -> bool:
    return os.environ.get("PET_IMAGE_TOOL_ACCOUNT_MODE", "").strip().lower() == "required"


def _server_workbench_only() -> bool:
    value = os.environ.get("PET_IMAGE_TOOL_WORKBENCH_ONLY", "").strip().lower()
    return value in {"1", "true", "yes"} or (not value and _operator_accounts_path() is not None)


def _health_payload(state: WebAppState) -> tuple[dict, HTTPStatus]:
    database = {"status": "not_configured"}
    store = state.platform_store
    if hasattr(store, "execute"):
        try:
            store.execute("SELECT 1 AS ok")
            database = {"status": "ok"}
        except Exception as exc:  # noqa: BLE001
            _rollback_platform_store(store)
            database = {"status": "error", "error": str(exc)}
            return {"ok": False, "service": "ok", "database": database}, HTTPStatus.SERVICE_UNAVAILABLE
        _rollback_platform_store(store)
    return {"ok": True, "service": "ok", "database": database}, HTTPStatus.OK


def _make_handler(state: WebAppState):
    static_root = Path(__file__).parent / "web_static"
    admin_paths = {
        "/api/model-create",
        "/api/model-delete",
        "/api/prompt-update",
        "/api/build-asset-prompts",
        "/api/audit",
        "/api/ark-key",
        "/api/admin/account-ark-key",
        "/api/admin/account-status",
        "/api/regenerate",
        "/api/review-regenerate-imagegen",
        "/api/delivery-export",
        "/api/product-mapping",
        "/api/product-root",
        "/api/select-directory",
        "/api/list-directories",
        "/api/batch-preflight",
        "/api/open-output-directory",
    }

    class WebHandler(BaseHTTPRequestHandler):
        def finish(self) -> None:
            try:
                super().finish()
            finally:
                _close_platform_store_thread_connection(state.platform_store)

        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                query = parse_qs(parsed.query)
                handoff_token = str(query.get("workbench_token", [""])[0]).strip()
                if handoff_token:
                    self._login_with_workbench_handoff(handoff_token)
                    return
                if _server_workbench_only() and self._current_user() is None:
                    self._send_file(static_root / "index.html")
                    return
                self._send_file(static_root / "index.html")
                return
            if parsed.path.startswith("/static/"):
                relative_path = unquote(parsed.path.removeprefix("/static/"))
                static_path = static_root / relative_path
                if "\x00" in relative_path or not _is_path_inside(static_path, static_root):
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                self._send_file(static_path)
                return
            if parsed.path == "/api/image-provider-config":
                if self._reject_unauthenticated_for_account_mode():
                    return
                user = self._current_user()
                if user is None:
                    self._send_json({"ok": False, "error": "请先登录。"}, HTTPStatus.UNAUTHORIZED)
                    return
                self._send_json({"ok": True, "image_provider_config": _account_image_provider_config(state, user)})
                return
            if parsed.path == "/api/health":
                payload, status = _health_payload(state)
                self._send_json(payload, status)
                return
            if parsed.path == "/api/state":
                if self._account_mode_enabled() and self._current_user() is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return
                payload = build_api_payload(state, include_history=False)
                payload["navigation"] = {
                    "workbench_url": os.environ.get("PETCIRCLE_WORKBENCH_URL", "").strip()
                }
                user = self._current_user()
                payload["imagegen_tasks"] = _visible_imagegen_task_records(
                    payload.get("imagegen_tasks", []),
                    user,
                    account_mode_enabled=self._account_mode_enabled(),
                    can_manage_user=self._admin_can_manage_user,
                )
                payload["review"] = _visible_review_payload(
                    state,
                    payload.get("review", {}),
                    user,
                    account_mode_enabled=self._account_mode_enabled(),
                    account_mode_required=self._account_mode_required(),
                    can_manage_user=self._admin_can_manage_user,
                )
                payload["review_asset_summary"] = self._review_asset_summary_for_current_user()
                payload["review_trash_count"] = self._review_trash_response_payload(purge=False)["count"]
                payload["review_trash_retention_hours"] = REVIEW_TRASH_RETENTION_HOURS
                payload["imagegen_quota"] = self._account_imagegen_quota(user)
                if user is not None:
                    payload["preferences"] = _load_account_web_ui_preferences(state.config, user)
                    payload["account"] = self._public_user(user)
                    payload["billing"] = {}
                    store = _platform_store(state)
                    try:
                        payload["cost_reference"] = {
                            "unit_price_cents": BillingService(store).current_price_for_user(int(user["id"]))
                            or DEFAULT_IMAGE_UNIT_PRICE_CENTS
                        }
                    finally:
                        _rollback_platform_store(store)
                    payload["image_provider_config"] = _account_image_provider_config(state, user)
                    payload["ark_readiness"] = _account_ark_readiness_payload(state, user)
                    payload["libraries"] = self._scene_libraries_for_user(payload.get("libraries", {}), user)
                    if self._account_mode_enabled() and user.get("role") != "admin":
                        payload["config"] = {}
                        payload["ark_readiness"] = _public_ark_readiness_payload(payload["ark_readiness"])
                        payload["libraries"] = _public_asset_libraries(payload.get("libraries", {}))
                else:
                    payload["libraries"] = self._scene_libraries_for_user(payload.get("libraries", {}), None)
                self._send_json(payload)
                return
            if parsed.path == "/api/scan":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                if self._reject_forbidden_product_scan_root(query):
                    return
                scan_config = None
                user = self._current_user()
                if not self._account_mode_enabled():
                    scan_config = state.config
                elif user is not None and user.get("role") == "admin":
                    requested_root = str(query.get("root", [""])[0]).strip()
                    if requested_root:
                        _save_account_web_ui_preferences(state.config, user, {"product_root": str(Path(requested_root).expanduser())})
                payload = _scan_products_for_api(query, config=scan_config)
                if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                    payload = _public_product_scan_payload(payload)
                self._send_json(payload)
                return
            if parsed.path == "/api/imagegen-tasks":
                if self._reject_unauthenticated_for_account_mode():
                    return
                scope = parse_qs(parsed.query).get("scope", ["today"])[0]
                if scope not in {"today", "history"}:
                    self._send_json({"ok": False, "error": "请选择有效的任务范围。"}, HTTPStatus.BAD_REQUEST)
                    return
                records = _imagegen_task_records(state, scope=scope)
                self._send_json(
                    {
                        "ok": True,
                        "tasks": self._visible_imagegen_tasks(records),
                        "imagegen_quota": self._account_imagegen_quota(self._current_user()),
                    }
                )
                return
            if parsed.path == "/api/review":
                if self._reject_unauthenticated_for_account_mode():
                    return
                user = self._current_user()
                review = _visible_review_payload(
                    state,
                    _load_review_payload(state.config),
                    user,
                    account_mode_enabled=self._account_mode_enabled(),
                    account_mode_required=self._account_mode_required(),
                    can_manage_user=self._admin_can_manage_user,
                )
                self._send_json(
                    {
                        "ok": True,
                        "review": review,
                        "trash_count": self._review_trash_response_payload(purge=False)["count"],
                        "retention_hours": REVIEW_TRASH_RETENTION_HOURS,
                    }
                )
                return
            if parsed.path == "/api/review-trash":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._send_json({"ok": True, **self._review_trash_response_payload(purge=True)})
                return
            if parsed.path == "/api/review-asset-summary":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._send_json({"ok": True, "summary": self._review_asset_summary_for_current_user()})
                return
            if parsed.path == "/api/consumption/operator-daily-summary":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                start_date = _parse_date_filter(str(query.get("startDate", [""])[0]))
                end_date = _parse_date_filter(str(query.get("endDate", [""])[0]))
                user = self._current_user()
                all_records = _all_billing_records(state)
                if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                    records = [record for record in all_records if _imagegen_task_billing_user_id(record) == int(user["id"])]
                else:
                    records = self._visible_imagegen_tasks(all_records)
                rows = _operator_daily_consumption_summary(
                    state,
                    records,
                    user_ids=self._visible_account_ids_for_current_user(),
                    start_date=start_date,
                    end_date=end_date,
                )
                self._send_json({"ok": True, "rows": rows})
                return
            if parsed.path == "/api/consumption/cost-dashboard":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                start_date = _parse_date_filter(str(query.get("startDate", [""])[0]))
                end_date = _parse_date_filter(str(query.get("endDate", [""])[0]))
                raw_provider = str(query.get("provider", ["all"])[0]).strip().lower()
                try:
                    provider = "all" if raw_provider in {"", "all"} else _image_provider(raw_provider)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                user = self._current_user()
                raw_records = _all_billing_records(state)
                is_non_admin = bool(self._account_mode_enabled() and user is not None and user.get("role") != "admin")
                if is_non_admin:
                    records = [record for record in raw_records if _imagegen_task_billing_user_id(record) == int(user["id"])]
                else:
                    records = self._visible_imagegen_tasks(raw_records)
                dashboard = _provider_cost_dashboard(
                    state,
                    records,
                    start_date=start_date,
                    end_date=end_date,
                    visible_user_ids=self._visible_account_ids_for_current_user(),
                    provider=provider,
                    strict_visible_only=is_non_admin,
                )
                self._send_json({"ok": True, **dashboard})
                return
            if parsed.path == "/api/imagegen-task-download":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                task_id = str(query.get("taskId", [""])[0]).strip()
                record = _imagegen_task_record_for_task_id(state, task_id)
                if record is None:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                if self._reject_forbidden_imagegen_record(record):
                    return
                try:
                    zip_path = _imagegen_task_download_zip_path(state, record)
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "NO_OUTPUT_FILES"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_file(zip_path)
                return
            if parsed.path == "/api/review-approved-download":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                job_ids_text = ",".join(query.get("jobIds", []))
                job_ids = [job_id.strip() for job_id in job_ids_text.split(",") if job_id.strip()]
                items = [self._review_item_for_job_id(job_id) for job_id in job_ids]
                visible_items = [
                    item
                    for item in items
                    if isinstance(item, dict)
                    and Path(str(item.get("output_path", ""))).expanduser().exists()
                ]
                try:
                    zip_path = _review_approved_download_zip_path(state, self._review_response_payload(), job_ids)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                except FileNotFoundError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
                    return
                _append_review_asset_events(state, "download", visible_items, self._current_user())
                self._send_file(zip_path)
                return
            if parsed.path == "/api/product-uploads":
                if self._reject_unauthenticated_for_account_mode():
                    return
                user = self._current_user()
                accounts = self._admin_accounts_payload_for_user(int(user["id"])) if user is not None and user.get("role") == "admin" else None
                self._send_json(
                    {
                        "ok": True,
                        "uploads": _product_upload_items(state.config, user, accounts=accounts),
                        "products": _product_upload_products(state.config, user, accounts=accounts),
                    }
                )
                return
            if parsed.path == "/api/plans":
                if self._reject_unauthenticated_for_account_mode():
                    return
                user = self._current_user()
                plans = []
                if user is not None:
                    store = _platform_store(state)
                    plan_service = PlanService(store)
                    if user.get("role") == "admin":
                        visible_accounts = self._admin_accounts_payload_for_user(int(user["id"]))
                        source_plans = plan_service.list_admin_plans(admin_user_id=int(user["id"]))
                        source_plans = self._filter_plans_for_admin_scope(source_plans, int(user["id"]))
                        account_names = self._account_name_map(visible_accounts)
                    else:
                        source_plans = plan_service.list_user_plans(int(user["id"]))
                        account_names = {int(user["id"]): str(user.get("username", ""))}
                    plans = [self._plan_payload(plan, account_names, include_product_root=user.get("role") == "admin") for plan in source_plans]
                self._send_json({"ok": True, "plans": plans})
                return
            if parsed.path == "/api/billing/ledger":
                user = self._current_user()
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return
                query = parse_qs(parsed.query)
                try:
                    target_user_id = int(query.get("userId", [user["id"]])[0])
                except (TypeError, ValueError):
                    self._send_json({"ok": False, "error": "INVALID_LEDGER_INPUT"}, HTTPStatus.BAD_REQUEST)
                    return
                if target_user_id != int(user["id"]) and user.get("role") != "admin":
                    self._send_json({"ok": False, "error": "ADMIN_REQUIRED"}, HTTPStatus.FORBIDDEN)
                    return
                store = _platform_store(state)
                if target_user_id != int(user["id"]):
                    can_manage = AccountService(store).can_manage_account(int(user["id"]), target_user_id)
                    _rollback_platform_store(store)
                    if not can_manage:
                        self._send_json({"ok": False, "error": "TARGET_ACCOUNT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                        return
                date_text = str(query.get("date", [""])[0]).strip() or None
                ledger = [self._ledger_payload(entry) for entry in ReportingService(store).ledger_for_user(target_user_id, date_text=date_text)]
                self._send_json({"ok": True, "ledger": ledger})
                return
            if parsed.path == "/api/admin/accounts":
                user = self._current_user()
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return
                if user.get("role") != "admin":
                    self._send_json({"ok": False, "error": "ADMIN_REQUIRED"}, HTTPStatus.FORBIDDEN)
                    return
                self._send_json({"ok": True, "accounts": self._admin_accounts_payload_for_user(int(user["id"]))})
                return
            if parsed.path == "/api/admin/reports/daily":
                user = self._require_admin_user()
                if user is None:
                    return
                query = parse_qs(parsed.query)
                date_text = str(query.get("date", [""])[0]).strip() or None
                try:
                    report_user_id = int(query.get("userId", [""])[0]) if str(query.get("userId", [""])[0]).strip() else None
                except (TypeError, ValueError):
                    self._send_json({"ok": False, "error": "INVALID_REPORT_INPUT"}, HTTPStatus.BAD_REQUEST)
                    return
                store = _platform_store(state)
                if report_user_id is not None and report_user_id != int(user["id"]):
                    can_manage = AccountService(store).can_manage_account(int(user["id"]), report_user_id)
                    _rollback_platform_store(store)
                    if not can_manage:
                        self._send_json({"ok": False, "error": "TARGET_ACCOUNT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                        return
                visible_accounts = self._admin_accounts_payload_for_user(int(user["id"]))
                scoped_user_ids = [int(account["id"]) for account in visible_accounts] if report_user_id is None else None
                reporting = ReportingService(store)
                account_names = self._account_name_map(visible_accounts)
                daily_rows = reporting.daily_account_summary(date_text, user_id=report_user_id, user_ids=scoped_user_ids)
                detail_rows = reporting.model_scene_style_summary(user_id=report_user_id, date_text=date_text, user_ids=scoped_user_ids)
                if report_user_id is None:
                    daily_rows = self._filter_rows_for_admin_scope(daily_rows, int(user["id"]))
                    detail_rows = self._filter_rows_for_admin_scope(detail_rows, int(user["id"]))
                self._send_json(
                    {
                        "ok": True,
                        "daily": self._with_account_names(daily_rows, account_names),
                        "model_scene_style": self._with_account_names(detail_rows, account_names),
                    }
                )
                return
            if parsed.path == "/api/consumption/report":
                if self._reject_unauthenticated_for_account_mode():
                    return
                user = self._current_user()
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return
                query = parse_qs(parsed.query)
                start_date = str(query.get("startDate", [""])[0]).strip() or None
                end_date = str(query.get("endDate", [""])[0]).strip() or None
                try:
                    report_user_id = int(query.get("userId", [""])[0]) if str(query.get("userId", [""])[0]).strip() else None
                except (TypeError, ValueError):
                    self._send_json({"ok": False, "error": "INVALID_REPORT_INPUT"}, HTTPStatus.BAD_REQUEST)
                    return
                store = _platform_store(state)
                reporting = ReportingService(store)
                if user.get("role") == "admin":
                    visible_accounts = self._admin_accounts_payload_for_user(int(user["id"]))
                    account_names = self._account_name_map(visible_accounts)
                    if report_user_id is not None and report_user_id != int(user["id"]):
                        can_manage = AccountService(store).can_manage_account(int(user["id"]), report_user_id)
                        _rollback_platform_store(store)
                        if not can_manage:
                            self._send_json({"ok": False, "error": "TARGET_ACCOUNT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                            return
                    scoped_user_ids = [int(account["id"]) for account in visible_accounts] if report_user_id is None else None
                    rows = reporting.account_consumption_summary(
                        start_date=start_date,
                        end_date=end_date,
                        user_id=report_user_id,
                        user_ids=scoped_user_ids,
                    )
                    if report_user_id is None:
                        rows = self._filter_rows_for_admin_scope(rows, int(user["id"]))
                else:
                    account_names = {int(user["id"]): str(user.get("username", ""))}
                    rows = reporting.account_consumption_summary(
                        start_date=start_date,
                        end_date=end_date,
                        user_id=int(user["id"]),
                    )
                self._send_json(
                    {
                        "ok": True,
                        "start_date": start_date,
                        "end_date": end_date,
                        "summary": self._with_account_names(rows, account_names),
                        "billing_note": "火山账单可能有延迟，页面金额用于日常管理，最终金额以火山实际账单为准。",
                    }
                )
                return
            if parsed.path == "/api/ark-key":
                if self._reject_non_admin_for_account_mode():
                    return
                self._send_json({"ok": True, "ark_readiness": _ark_readiness_payload(state), "env_path": str(_ark_env_path(state))})
                return
            if parsed.path == "/api/selling-points/config":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_config()
                return
            if parsed.path == "/api/selling-points/history":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_history()
                return
            if parsed.path == "/api/selling-points/image":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_image(parse_qs(parsed.query))
                return
            if parsed.path == "/api/selling-points/download":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_download(parse_qs(parsed.query))
                return
            if parsed.path == "/media":
                if self._reject_unauthenticated_for_account_mode():
                    return
                query = parse_qs(parsed.query)
                review_trash_id = str(query.get("reviewTrash", [""])[0]).strip()
                if review_trash_id:
                    entry = get_review_trash_entry(state.config.log_root, review_trash_id)
                    if entry is None:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    if not self._current_user_can_access_review_trash_entry(entry):
                        self.send_error(HTTPStatus.FORBIDDEN)
                        return
                    path = Path(str(entry.get("trash_path", ""))).expanduser()
                    if not path.exists() or not path.is_file():
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    if query.get("preview", [""])[0] == "1":
                        send_list_preview(self, path)
                    else:
                        self._send_file(path)
                    return
                review_job_id = str(query.get("reviewJob", [""])[0]).strip()
                if review_job_id:
                    item = self._review_item_for_job_id(review_job_id)
                    if item is None:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    if self._reject_forbidden_review_job_id(review_job_id, item=item):
                        return
                    path = Path(str(item.get("output_path", ""))).expanduser()
                    if not path.exists() or not path.is_file():
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    if query.get("preview", [""])[0] == "1":
                        send_list_preview(self, path)
                    else:
                        self._send_file(path)
                    return
                asset_type = str(query.get("asset", [""])[0]).strip()
                if asset_type:
                    user = self._current_user()
                    if asset_type == "scene":
                        scene_id = str(query.get("id", [""])[0]).strip()
                        if not self._current_user_can_view_scene(scene_id):
                            self.send_error(HTTPStatus.FORBIDDEN)
                            return
                    preferences = _effective_account_web_ui_preferences(state.config, user) if user is not None else _load_web_ui_preferences(state.config)
                    path = _asset_media_path_from_query(state.config, query, preferences=preferences)
                    if path is None:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    if asset_type == "product":
                        if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                            product_root = _account_product_upload_root(state.config, user)
                        else:
                            product_root = Path(str(preferences.get("product_root", "")).strip()).expanduser()
                        if not str(product_root).strip() or not _is_path_inside(path, product_root):
                            self.send_error(HTTPStatus.FORBIDDEN)
                            return
                    elif not _is_allowed_media_path(state.config, path):
                        self.send_error(HTTPStatus.FORBIDDEN)
                        return
                else:
                    path = Path(unquote(query.get("path", [""])[0]))
                    if _is_path_inside(path.expanduser(), state.config.scene_library_path.expanduser()):
                        if not self._current_user_can_view_scene_path(path):
                            self.send_error(HTTPStatus.FORBIDDEN)
                            return
                    if not _is_allowed_media_path(state.config, path):
                        self.send_error(HTTPStatus.FORBIDDEN)
                        return
                if self._reject_forbidden_media_path(path):
                    return
                if query.get("preview", [""])[0] == "1":
                    send_list_preview(self, path)
                else:
                    self._send_file(path)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in admin_paths and self._reject_non_admin_for_account_mode():
                return
            if parsed.path == "/api/model-create":
                self._send_json(
                    {
                        "ok": False,
                        "error": "网页新增模特已关闭，模特预设统一通过系统代码新增并部署。",
                    },
                    HTTPStatus.FORBIDDEN,
                )
                return
            if parsed.path == "/api/scene-create":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._create_scene_preset()
                return
            if parsed.path == "/api/product-upload":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._upload_product_folder()
                return
            try:
                max_json_bytes = 25 * 1024 * 1024 if parsed.path == "/api/selling-points/generate" else 5 * 1024 * 1024
                payload = self._read_json(max_bytes=max_json_bytes)
            except ValueError as exc:
                status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE if str(exc) == "payload_too_large" else HTTPStatus.BAD_REQUEST
                self._send_json({"ok": False, "error": str(exc)}, status)
                return
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                return
            if parsed.path in {"/api/image-provider-selection", "/api/image-provider-key", "/api/admin/account-image-provider-key", "/api/export-imagegen-batch", "/api/imagegen-run", "/api/ark-imagegen-run", "/api/review-regenerate-imagegen"}:
                if not isinstance(payload, dict):
                    self._send_json({"ok": False, "error": "提交内容无效，请重试。"}, HTTPStatus.BAD_REQUEST)
                    return
                if "provider" in payload:
                    try:
                        _image_provider(payload["provider"])
                    except ValueError as exc:
                        self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                        return
            if parsed.path == "/api/image-provider-selection":
                self._select_image_provider(payload)
                return
            if parsed.path in {"/api/image-provider-key", "/api/admin/account-image-provider-key"}:
                self._save_image_provider_key(payload, admin_target=parsed.path.startswith("/api/admin/"))
                return
            if parsed.path == "/api/product-upload-delete":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._delete_product_upload(payload)
                return
            if parsed.path == "/api/auth/register":
                if not isinstance(payload, dict):
                    self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": False, "error": "PUBLIC_REGISTRATION_DISABLED"}, HTTPStatus.FORBIDDEN)
                return
            if parsed.path == "/api/auth/login":
                if not isinstance(payload, dict):
                    self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                    return
                if _server_workbench_only():
                    self._send_json({"ok": False, "error": "WORKBENCH_LOGIN_REQUIRED"}, HTTPStatus.FORBIDDEN)
                    return
                self._login(payload)
                return
            if parsed.path == "/api/auth/logout":
                self._logout()
                return
            if self._reject_unauthenticated_for_account_mode():
                return
            if parsed.path == "/api/admin/recharge":
                self._send_json({"ok": False, "error": "RECHARGE_DISABLED"}, HTTPStatus.GONE)
                return
            if parsed.path == "/api/admin/subaccount":
                self._admin_create_subaccount(payload)
                return
            if parsed.path == "/api/admin/price":
                self._send_json({"ok": False, "error": "BILLING_ARCHIVED"}, HTTPStatus.GONE)
                return
            if parsed.path == "/api/admin/reference-price":
                self._admin_reference_price(payload)
                return
            if parsed.path == "/api/admin/account-status":
                self._admin_account_status(payload)
                return
            if parsed.path == "/api/admin/account-ark-key":
                self._admin_account_ark_key(payload)
                return
            if parsed.path == "/api/consumption/warning-line":
                self._save_consumption_warning_line(payload)
                return
            if parsed.path == "/api/ark-key":
                self._save_ark_key(payload)
                return
            if parsed.path == "/api/audit":
                self._audit_outputs(payload)
                return
            if parsed.path == "/api/review-status":
                self._update_review_status(payload)
                return
            if parsed.path == "/api/review-status-bulk":
                self._update_review_status_bulk(payload)
                return
            if parsed.path == "/api/review-quality":
                self._update_review_quality(payload)
                return
            if parsed.path == "/api/review-quality-bulk":
                self._update_review_quality_bulk(payload)
                return
            if parsed.path == "/api/review-delete":
                self._delete_review_item(payload)
                return
            if parsed.path == "/api/review-delete-files":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._delete_review_files(payload)
                return
            if parsed.path == "/api/review-trash-restore":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._restore_review_trash_files(payload)
                return
            if parsed.path == "/api/review-download-record":
                self._record_review_download(payload)
                return
            if parsed.path == "/api/review-delete-all":
                self._delete_all_review_items()
                return
            if parsed.path == "/api/model-delete":
                self._send_json(
                    {"ok": False, "error": "网页删除模特已关闭，模特预设统一通过系统代码维护并部署。"},
                    HTTPStatus.FORBIDDEN,
                )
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
            if parsed.path == "/api/product-root":
                self._save_product_root_preference(payload)
                return
            if parsed.path == "/api/select-directory":
                self._select_directory(payload)
                return
            if parsed.path == "/api/list-directories":
                self._list_directories(payload)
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
            if parsed.path == "/api/imagegen-run":
                self._export_imagegen_batch(payload)
                return
            if parsed.path == "/api/ark-imagegen-run":
                self._run_ark_imagegen_batch(payload)
                return
            if parsed.path == "/api/imagegen-batch-status":
                self._imagegen_batch_status(payload)
                return
            if parsed.path == "/api/imagegen-batch-import":
                self._import_imagegen_batch(payload)
                return
            if parsed.path == "/api/open-output-directory":
                self._open_output_directory(payload)
                return
            if parsed.path == "/api/imagegen-batch-cancel":
                self._cancel_imagegen_batch(payload)
                return
            if parsed.path == "/api/imagegen-task-delete":
                self._delete_imagegen_task(payload)
                return
            if parsed.path == "/api/delivery-export":
                self._export_delivery(payload)
                return
            if parsed.path == "/api/export-review-csv":
                self._export_review_csv()
                return
            if parsed.path == "/api/regenerate":
                self._regenerate_review_items(payload)
                return
            if parsed.path == "/api/review-regenerate-imagegen":
                self._export_review_regeneration_imagegen(payload)
                return
            if parsed.path == "/api/selling-points/translate":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_translate(payload)
                return
            if parsed.path == "/api/selling-points/generate":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_generate(payload)
                return
            if parsed.path == "/api/selling-points/delete":
                if self._reject_unauthenticated_for_account_mode():
                    return
                self._selling_points_delete(payload)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def _reject_non_admin_for_account_mode(self) -> bool:
            if not self._account_mode_enabled():
                return False
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return True
            if user is not None and user.get("role") == "admin":
                return False
            self._send_json({"ok": False, "error": "ADMIN_REQUIRED"}, HTTPStatus.FORBIDDEN)
            return True

        def _reject_unauthenticated_for_account_mode(self) -> bool:
            if not self._account_mode_enabled() or self._current_user() is not None:
                return False
            self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
            return True

        def _visible_imagegen_tasks(self, records: list[dict] | None = None) -> list[dict]:
            return _visible_imagegen_task_records(
                records if records is not None else _imagegen_task_records(state),
                self._current_user(),
                account_mode_enabled=self._account_mode_enabled(),
                can_manage_user=self._admin_can_manage_user,
            )

        def _review_asset_summary_for_current_user(self) -> dict:
            if not self._account_mode_enabled():
                return _review_asset_event_summary(state)
            user = self._current_user()
            if user is None:
                return _review_asset_event_summary(state, set())
            try:
                current_user_id = int(user["id"])
            except (TypeError, ValueError):
                return _review_asset_event_summary(state, set())
            if user.get("role") == "admin":
                account_ids = {
                    int(account["id"])
                    for account in self._admin_accounts_payload_for_user(current_user_id)
                    if str(account.get("id", "")).strip()
                }
                return _review_asset_event_summary(state, account_ids)
            return _review_asset_event_summary(state, {current_user_id})

        def _visible_account_ids_for_current_user(self) -> set[int] | None:
            if not self._account_mode_enabled():
                return None
            user = self._current_user()
            if user is None:
                return set()
            try:
                current_user_id = int(user["id"])
            except (TypeError, ValueError):
                return set()
            if user.get("role") == "admin":
                return {
                    int(account["id"])
                    for account in self._admin_accounts_payload_for_user(current_user_id)
                    if str(account.get("id", "")).strip()
                }
            return {current_user_id}

        def _admin_can_manage_user(self, target_user_id: int) -> bool:
            user = self._current_user()
            if user is None or user.get("role") != "admin":
                return False
            store = _platform_store(state)
            try:
                return AccountService(store).can_manage_account(int(user["id"]), target_user_id)
            finally:
                _rollback_platform_store(store)

        def _scene_libraries_for_user(self, libraries: dict, user: Mapping[str, object] | None) -> dict:
            payload = dict(libraries or {})
            scenes = [dict(item) for item in payload.get("scenes", []) if isinstance(item, dict)]
            payload["scenes"] = decorate_visible_scenes(
                state.config.scene_library_path,
                scenes,
                self._admin_accounts_payload(),
                user,
            )
            return payload

        def _current_user_can_view_scene(self, scene_id: str) -> bool:
            if not scene_id:
                return False
            scenes = scan_asset_libraries(state.config).get("scenes", [])
            entry = scene_entry(
                state.config.scene_library_path,
                scene_id,
                scenes,
                self._admin_accounts_payload(),
            )
            return bool(entry) and can_view_scene(entry, self._current_user())

        def _current_user_can_view_scene_path(self, path: Path) -> bool:
            target = path.expanduser()
            scenes = scan_asset_libraries(state.config).get("scenes", [])
            for scene in scenes:
                raw_path = Path(str(scene.get("path", ""))).expanduser()
                if not str(raw_path):
                    continue
                matches = target == raw_path or (raw_path.is_dir() and _is_path_inside(target, raw_path))
                if matches:
                    return self._current_user_can_view_scene(str(scene.get("id") or scene.get("name") or ""))
            return False

        def _reject_forbidden_scenes(self, scene_ids: list[str]) -> bool:
            if not self._account_mode_enabled():
                return False
            forbidden = [scene_id for scene_id in scene_ids if not self._current_user_can_view_scene(scene_id)]
            if not forbidden:
                return False
            self._send_json(
                {
                    "ok": False,
                    "error": f"无权使用场景：{forbidden[0]}",
                    "code": "SCENE_ACCESS_FORBIDDEN",
                },
                HTTPStatus.FORBIDDEN,
            )
            return True

        def _visible_review_payload(self, review: dict) -> dict:
            return _visible_review_payload(
                state,
                review,
                self._current_user(),
                account_mode_enabled=self._account_mode_enabled(),
                account_mode_required=self._account_mode_required(),
                can_manage_user=self._admin_can_manage_user,
            )

        def _current_user_can_access_imagegen_record(self, record: dict | None) -> bool:
            if not self._account_mode_enabled():
                return True
            user = self._current_user()
            if user is None:
                return False
            if user.get("role") == "admin":
                if not record:
                    return True
                billing_user_id = _imagegen_task_billing_user_id(record)
                return billing_user_id is None or self._admin_can_manage_user(billing_user_id)
            if not record:
                return False
            try:
                return _imagegen_task_billing_user_id(record) == int(user["id"])
            except (KeyError, TypeError, ValueError):
                return False

        def _reject_forbidden_imagegen_record(self, record: dict | None) -> bool:
            if self._current_user_can_access_imagegen_record(record):
                return False
            if self._current_user() is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return True
            self._send_json({"ok": False, "error": "IMAGEGEN_TASK_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
            return True

        def _reject_forbidden_imagegen_package(self, package_path: Path) -> bool:
            return self._reject_forbidden_imagegen_record(_imagegen_task_record_for_package(state, package_path))

        def _reject_forbidden_media_path(self, path: Path) -> bool:
            if not self._account_mode_enabled():
                return False
            user = self._current_user()
            if _is_path_inside(path.expanduser(), state.config.scene_library_path.expanduser()):
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return True
                if self._current_user_can_view_scene_path(path):
                    return False
                self._send_json({"ok": False, "error": "MEDIA_FILE_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            product_uploads_root = _product_uploads_root(state.config)
            if _is_path_inside(path.expanduser(), product_uploads_root.expanduser()):
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return True
                accounts = self._admin_accounts_payload_for_user(int(user["id"])) if user.get("role") == "admin" else None
                allowed_roots = _account_product_upload_roots_for_user(state.config, user, accounts=accounts)
                if any(_is_path_inside(path.expanduser(), root.expanduser()) for root in allowed_roots):
                    return False
                self._send_json({"ok": False, "error": "MEDIA_FILE_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            prepared_inputs_root = state.config.log_root.parent / "web_prepared_inputs"
            if _is_path_inside(path.expanduser(), state.config.log_root.expanduser()) or _is_path_inside(path.expanduser(), prepared_inputs_root.expanduser()):
                if user is not None and user.get("role") == "admin":
                    return False
                self._send_json({"ok": False, "error": "MEDIA_FILE_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            if not _is_path_inside(path.expanduser(), state.config.output_root.expanduser()):
                return False
            return self._reject_forbidden_imagegen_record(_imagegen_task_record_for_media_path(state, path))

        def _package_response_fields(self, package_path: Path, task: dict | None = None) -> dict:
            fields = {"package_path": str(package_path)}
            user = self._current_user()
            if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                record = task or _imagegen_task_record_for_package(state, package_path)
                task_id = str(record.get("task_id", "")).strip() if record else ""
                if task_id:
                    return {"package_ref": task_id}
            if not self._account_mode_enabled() or user is None or user.get("role") == "admin":
                fields["package_url"] = _media_url(package_path)
            return fields

        def _reject_forbidden_existing_imagegen_package(self, package_path: Path) -> bool:
            record = _imagegen_task_record_for_package(state, package_path)
            if record is None:
                if not self._account_mode_enabled():
                    return False
                user = self._current_user()
                if user is not None and user.get("role") == "admin":
                    return False
                self._send_json({"ok": False, "error": "IMAGEGEN_TASK_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            return self._reject_forbidden_imagegen_record(record)

        def _reject_forbidden_imagegen_task_id(self, task_id: str) -> bool:
            return self._reject_forbidden_imagegen_record(_imagegen_task_record_for_task_id(state, task_id))

        def _reject_forbidden_product_scan_root(self, query: dict[str, list[str]]) -> bool:
            if not self._account_mode_enabled():
                return False
            user = self._current_user()
            if user is None or user.get("role") == "admin":
                return False
            allowed_root = _account_product_upload_root(state.config, user)
            requested_root_text = str(query.get("root", [""])[0]).strip()
            if not requested_root_text:
                self._send_json({"ok": False, "error": "PRODUCT_ROOT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            if not _is_path_inside(Path(requested_root_text).expanduser(), allowed_root.expanduser()):
                self._send_json({"ok": False, "error": "PRODUCT_ROOT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            return False

        def _reject_forbidden_product_root(self, product_root: Path) -> bool:
            if not self._account_mode_enabled():
                return False
            user = self._current_user()
            if user is None or user.get("role") == "admin":
                return False
            allowed_root = _account_product_upload_root(state.config, user)
            if not _is_path_inside(product_root.expanduser(), allowed_root.expanduser()):
                self._send_json({"ok": False, "error": "PRODUCT_ROOT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            return False

        def _reject_forbidden_output_root(self, output_root: Path | None) -> bool:
            if output_root is None or not self._account_mode_enabled():
                return False
            user = self._current_user()
            if user is None or user.get("role") == "admin":
                return False
            allowed_output_root = (
                _account_output_base_root(state.config)
                / f"{_safe_storage_segment(_user_id_text(user))}-{_safe_storage_segment(_username_text(user))}"
            )
            if not _is_path_inside(output_root.expanduser(), allowed_output_root.expanduser()):
                self._send_json({"ok": False, "error": "OUTPUT_ROOT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return True
            return False

        def _package_path_from_payload(self, payload: dict) -> Path | None:
            package_path_text = str(payload.get("packagePath", "")).strip()
            package_ref = str(payload.get("packageRef", payload.get("taskId", ""))).strip()
            if package_ref:
                record = _imagegen_task_record_for_task_id(state, package_ref)
                if record is None:
                    if package_ref.startswith("/") or package_ref.endswith(".jsonl"):
                        return Path(package_ref).expanduser()
                    self._send_json({"ok": False, "error": "IMAGEGEN_TASK_NOT_FOUND"}, HTTPStatus.NOT_FOUND)
                    return None
                return Path(str(record.get("package_path", ""))).expanduser()
            if self._account_mode_enabled() and not package_path_text:
                self._send_json({"ok": False, "error": "PACKAGE_PATH_REQUIRED"}, HTTPStatus.BAD_REQUEST)
                return None
            return Path(package_path_text).expanduser() if package_path_text else state.config.log_root / "imagegen_batch_jobs.jsonl"

        def _review_item_for_job_id(self, job_id: str) -> dict | None:
            for item in _load_review_payload(state.config).get("items", []):
                if isinstance(item, dict) and str(item.get("job_id", "")) == job_id:
                    return item
            return None

        def _reject_forbidden_review_job_id(self, job_id: str, *, item: dict | None = None) -> bool:
            if not self._account_mode_enabled():
                return False
            # Only the media GET passes the item it just resolved; other callers still look it up.
            if item is None:
                item = self._review_item_for_job_id(job_id)
            if item is None:
                return False
            visible = self._visible_review_payload({"summary": {}, "items": [item]}).get("items", [])
            if visible:
                return False
            self._send_json({"ok": False, "error": "REVIEW_ITEM_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
            return True

        def _review_response_payload(self) -> dict:
            return self._visible_review_payload(_load_review_payload(state.config))

        def _delete_visible_review_items(self) -> None:
            if not self._account_mode_enabled():
                state.service.delete_all_review_manifest_items(state.config)
                return
            visible_job_ids = {
                str(item.get("job_id", ""))
                for item in self._review_response_payload().get("items", [])
                if isinstance(item, dict) and str(item.get("job_id", ""))
            }
            manifest_path = state.config.log_root / "review_manifest.json"
            lock = getattr(state.service, "_review_manifest_lock", _REVIEW_FALLBACK_LOCK)
            with lock:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                if visible_job_ids:
                    payload["items"] = [
                        item
                        for item in payload.get("items", [])
                        if not (isinstance(item, dict) and str(item.get("job_id", "")) in visible_job_ids)
                    ]
                payload["summary"] = PipelineService._review_summary(payload.get("items", []))
                _write_json_file_atomic(manifest_path, payload)

        def _remove_review_manifest_item(self, job_id: str) -> None:
            manifest_path = state.config.log_root / "review_manifest.json"
            lock = getattr(state.service, "_review_manifest_lock", _REVIEW_FALLBACK_LOCK)
            with lock:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                original_items = payload.get("items", [])
                items = [
                    item
                    for item in original_items
                    if not (isinstance(item, dict) and str(item.get("job_id", "")) == job_id)
                ]
                if len(items) == len(original_items):
                    raise KeyError(f"review item not found: {job_id}")
                payload["items"] = items
                payload["summary"] = PipelineService._review_summary(items)
                _write_json_file_atomic(manifest_path, payload)

        def _restore_review_manifest_items(self, restored_items: list[dict]) -> None:
            if not restored_items:
                return
            manifest_path = state.config.log_root / "review_manifest.json"
            lock = getattr(state.service, "_review_manifest_lock", _REVIEW_FALLBACK_LOCK)
            with lock:
                if manifest_path.exists():
                    try:
                        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                    except Exception:  # noqa: BLE001
                        payload = {"items": [], "summary": {}}
                else:
                    payload = {"items": [], "summary": {}}
                existing_items = [item for item in payload.get("items", []) if isinstance(item, dict)]
                restored_ids = {str(item.get("job_id", "")).strip() for item in restored_items if str(item.get("job_id", "")).strip()}
                restored_paths = {str(item.get("output_path", "")).strip() for item in restored_items if str(item.get("output_path", "")).strip()}
                filtered = [
                    item
                    for item in existing_items
                    if str(item.get("job_id", "")).strip() not in restored_ids
                    and str(item.get("output_path", "")).strip() not in restored_paths
                ]
                merged = list(restored_items) + filtered
                payload["items"] = merged
                payload["summary"] = PipelineService._review_summary(merged)
                _write_json_file_atomic(manifest_path, payload)

        def _review_trash_entry_owner_user_id(self, entry: dict) -> int | None:
            for key in ("operator_user_id", "deleted_by_user_id"):
                raw = entry.get(key)
                if raw not in (None, ""):
                    try:
                        return int(raw)
                    except (TypeError, ValueError):
                        pass
            item = entry.get("item")
            if isinstance(item, dict):
                record = _review_item_task_record(state, item)
                if record is not None:
                    return _imagegen_task_billing_user_id(record)
            return None

        def _current_user_can_access_review_trash_entry(self, entry: dict) -> bool:
            if not self._account_mode_enabled():
                return True
            user = self._current_user()
            if user is None:
                return False
            owner_id = self._review_trash_entry_owner_user_id(entry)
            if user.get("role") == "admin":
                if owner_id is None:
                    return True
                return bool(self._admin_can_manage_user(owner_id))
            try:
                current_user_id = int(user["id"])
            except (KeyError, TypeError, ValueError):
                return False
            return owner_id is not None and owner_id == current_user_id

        def _review_trash_response_payload(self, *, purge: bool = True) -> dict:
            entries = list_review_trash_entries(state.config.log_root, purge=purge)
            user = self._current_user()
            is_admin = bool(user is not None and user.get("role") == "admin") or not self._account_mode_enabled()
            visible_items: list[dict] = []
            for entry in entries:
                if not self._current_user_can_access_review_trash_entry(entry):
                    continue
                trash_id = str(entry.get("trash_id", ""))
                encoded_id = quote(trash_id, safe="")
                row = {
                    "trash_id": trash_id,
                    "job_id": str(entry.get("job_id", "")),
                    "product_name": str(entry.get("product_name", "")),
                    "model_label": str(entry.get("model_label", "")),
                    "model_breed": str(entry.get("model_breed", "")),
                    "scene_id": str(entry.get("scene_id", "")),
                    "view": str(entry.get("view", "")),
                    "deleted_at": str(entry.get("deleted_at", "")),
                    "expires_at": str(entry.get("expires_at", "")),
                    "remaining_seconds": int(entry.get("remaining_seconds", 0) or 0),
                    "downloaded_before_delete": bool(entry.get("downloaded_before_delete")),
                    "preview_url": f"/media?reviewTrash={encoded_id}&preview=1",
                    "image_url": f"/media?reviewTrash={encoded_id}",
                }
                if is_admin:
                    row["operator_username"] = str(entry.get("operator_username", "") or entry.get("deleted_by_username", ""))
                    row["deleted_by_username"] = str(entry.get("deleted_by_username", ""))
                visible_items.append(row)
            return {
                "retention_hours": REVIEW_TRASH_RETENTION_HOURS,
                "count": len(visible_items),
                "items": visible_items,
            }

        def _export_visible_review_csv(self) -> Path:
            if not self._account_mode_enabled():
                return state.service.export_review_manifest_csv(state.config)
            payload = self._review_response_payload()
            csv_path = state.config.log_root / "review_manifest.csv"
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            fields = [
                "job_id",
                "product_name",
                "model_breed",
                "model_id",
                "model_label",
                "scene_id",
                "view",
                "review_status",
                "manual_status",
                "review_note",
                "run_status",
                "generation_engine",
                "prompt_summary",
                "reference_images",
                "issues",
                "quality_issues",
                "product_semantic_checks",
                "width",
                "height",
                "product_similarity_score",
                "detected_subject",
                "detected_view",
                "view_confidence",
                "subject_confidence",
                "output_path",
                "input_root",
            ]
            with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.DictWriter(fh, fieldnames=fields)
                writer.writeheader()
                for item in payload.get("items", []):
                    writer.writerow({field: PipelineService._csv_value(field, item.get(field, "")) for field in fields})
            return csv_path

        def _account_mode_enabled(self) -> bool:
            return _server_account_mode_required() or bool(self.headers.get("X-Pet-Account-Mode", "").strip()) or _local_account_store_has_users(state)

        def _account_mode_required(self) -> bool:
            return _server_account_mode_required() or self.headers.get("X-Pet-Account-Mode", "").strip().lower() == "required"

        def _require_admin_user(self) -> dict | None:
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return None
            if user.get("role") != "admin":
                self._send_json({"ok": False, "error": "ADMIN_REQUIRED"}, HTTPStatus.FORBIDDEN)
                return None
            return user

        def _plan_payload(self, plan, account_names: dict[int, str] | None = None, *, include_product_root: bool = True) -> dict:
            username = (account_names or {}).get(int(plan.user_id), "")
            payload = {
                "id": plan.id,
                "user_id": plan.user_id,
                "username": username,
                "status": plan.status,
                "product_names": plan.product_names,
                "model_names": plan.model_names,
                "scene_names": plan.scene_names,
                "estimated_image_count": plan.estimated_image_count,
                "unit_price_cents": plan.unit_price_cents,
                "reserved_amount_cents": plan.reserved_amount_cents,
                "success_image_count": plan.success_image_count,
                "failed_image_count": plan.failed_image_count,
                "final_amount_cents": plan.final_amount_cents,
                "refund_amount_cents": plan.refund_amount_cents,
                "settled": plan.settled,
                "created_at": self._json_time(plan.created_at),
                "started_at": self._json_time(plan.started_at),
                "finished_at": self._json_time(plan.finished_at),
            }
            if include_product_root:
                payload["product_root"] = plan.product_root
            return payload

        def _ledger_payload(self, entry: dict) -> dict:
            payload = dict(entry)
            for key in ("created_at", "updated_at"):
                if key in payload:
                    payload[key] = self._json_time(payload[key])
            return payload

        def _json_time(self, value) -> str:
            if value is None:
                return ""
            if hasattr(value, "isoformat"):
                return value.isoformat()
            return str(value)

        def _admin_recharge(self, payload: dict) -> None:
            self._send_json({"ok": False, "error": "RECHARGE_DISABLED"}, HTTPStatus.GONE)

        def _admin_create_subaccount(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                return
            username = str(payload.get("username", "")).strip()
            password = str(payload.get("password", ""))
            try:
                store = _platform_store(state)
                user = AccountService(store).create_subaccount(int(admin["id"]), username, password)
                _commit_platform_store(store)
            except ValueError as exc:
                _rollback_platform_store(store)
                error = "username_exists" if str(exc) == "USERNAME_ALREADY_EXISTS" else str(exc)
                self._send_json({"ok": False, "error": error}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "user": self._public_user(user)})

        def _admin_set_price(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                if payload.get("imagePriceCents") is None:
                    raise ValueError("INVALID_PRICE_INPUT")
                image_price_cents = int(payload["imagePriceCents"])
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "INVALID_PRICE_INPUT"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                store = _platform_store(state)
                BillingService(store).set_price(int(admin["id"]), image_price_cents)
                _save_local_price_setting(state.config, int(admin["id"]), image_price_cents)
                _commit_platform_store(store)
            except ValueError as exc:
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "price": {"image_price_cents": image_price_cents}})

        def _admin_account_status(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                if payload.get("userId") is None:
                    raise ValueError("INVALID_ACCOUNT_STATUS_INPUT")
                user_id = int(payload["userId"])
                status = str(payload.get("status", "")).strip()
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "INVALID_ACCOUNT_STATUS_INPUT"}, HTTPStatus.BAD_REQUEST)
                return
            if user_id == int(admin["id"]) and status == "disabled":
                self._send_json({"ok": False, "error": "CANNOT_DISABLE_SELF"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                store = _platform_store(state)
                account = AccountService(store).update_user_status(user_id, status, admin_user_id=int(admin["id"]))
                _commit_platform_store(store)
            except ValueError as exc:
                _rollback_platform_store(store)
                status_code = HTTPStatus.FORBIDDEN if str(exc) == "TARGET_ACCOUNT_FORBIDDEN" else HTTPStatus.BAD_REQUEST
                self._send_json({"ok": False, "error": str(exc)}, status_code)
                return
            self._send_json({"ok": True, "account": self._public_user(account)})

        def _admin_account_ark_key(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                if payload.get("userId") is None:
                    raise ValueError("INVALID_ACCOUNT_ARK_KEY_INPUT")
                user_id = int(payload["userId"])
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "请选择要绑定的账号。"}, HTTPStatus.BAD_REQUEST)
                return
            api_key = str(payload.get("apiKey", "")).strip()
            split_item_id = str(payload.get("splitItemId", "")).strip()
            note = str(payload.get("note", "")).strip()
            endpoint = str(payload.get("endpoint", "https://ark.cn-beijing.volces.com/api/v3/images/generations")).strip()
            skip_remote_check = bool(payload.get("skipRemoteCheck", False))
            if not api_key:
                self._send_json({"ok": False, "error": "请填写这个账号的出图 Key。"}, HTTPStatus.BAD_REQUEST)
                return
            store = _platform_store(state)
            try:
                if not AccountService(store).can_manage_account(int(admin["id"]), user_id):
                    _rollback_platform_store(store)
                    self._send_json({"ok": False, "error": "TARGET_ACCOUNT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                    return
            except ValueError as exc:
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            validation = {"ok": True, "status": "verified", "message": "出图 Key 已保存。"} if skip_remote_check else _validate_ark_api_key(api_key, endpoint)
            if not validation.get("ok"):
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": validation.get("message", "出图 Key 校验失败。"), "validation": validation}, HTTPStatus.BAD_REQUEST)
                return
            if hasattr(store, "execute"):
                row = store.execute(
                    """
                    INSERT INTO account_ark_keys (user_id, api_key, split_item_id, note, updated_by, updated_at)
                    VALUES (%s, %s, %s, %s, %s, now())
                    ON CONFLICT (user_id) DO UPDATE
                    SET api_key = EXCLUDED.api_key,
                        split_item_id = EXCLUDED.split_item_id,
                        note = EXCLUDED.note,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = now()
                    RETURNING api_key, split_item_id, note, updated_at
                    """,
                    (user_id, api_key, split_item_id, note, int(admin["id"])),
                ).fetchone()
                _commit_platform_store(store)
                binding = _public_account_ark_key_binding(dict(row) if row else None)
            else:
                _local_account_ark_keys(store)[user_id] = {
                    "api_key": api_key,
                    "split_item_id": split_item_id,
                    "note": note,
                    "updated_by": int(admin["id"]),
                    "updated_at": datetime.now().isoformat(),
                }
                binding = _public_account_ark_key_binding(_local_account_ark_keys(store).get(user_id))
            self._send_json({"ok": True, "binding": binding, "validation": validation})

        def _admin_reference_price(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            try:
                unit_price_cents = int(payload.get("unitPriceCents"))
                if unit_price_cents <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "参考单价必须大于 0。"}, HTTPStatus.BAD_REQUEST)
                return
            store = _platform_store(state)
            try:
                BillingService(store).set_price(int(admin["id"]), unit_price_cents)
                _commit_platform_store(store)
            except Exception:
                _rollback_platform_store(store)
                raise
            self._send_json({"ok": True, "unit_price_cents": unit_price_cents})

        def _reserve_generation_balance(
            self,
            payload: dict,
            *,
            product_root: Path | None = None,
            package_path: Path | None = None,
            require_ark_key: bool = False,
        ) -> dict | None:
            if not self._account_mode_enabled():
                return None
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return {"reserved": False, "response_sent": True}

            store = _platform_store(state)
            user_id = int(user["id"])
            inputs = _estimate_generation_inputs(payload, product_root=product_root, package_path=package_path)
            estimated_image_count = int(inputs["estimated_image_count"])
            if estimated_image_count <= 0:
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": "INVALID_IMAGE_COUNT"}, HTTPStatus.BAD_REQUEST)
                return {"reserved": False, "response_sent": True}
            gen_provider = self._generation_provider(payload)
            gen_model = _resolve_generation_model(gen_provider, str(payload.get("arkModel") or ""), _account_ark_endpoint_id(state, user))
            fallback_price = BillingService(store).current_price_for_user(user_id) or DEFAULT_IMAGE_UNIT_PRICE_CENTS
            unit_price_cents = _estimate_model_unit_price_cents(
                provider=gen_provider,
                model=gen_model,
                input_images=2 if "5-5" in str(gen_model) else 1,
                fallback_cents=fallback_price,
            )
            required_amount_cents = unit_price_cents * estimated_image_count
            if require_ark_key and not self._generation_api_key(self._generation_provider(payload), user):
                _rollback_platform_store(store)
                self._send_json(
                    {"ok": False, "error": "当前账号尚未配置所选服务商的密钥，请先配置。"},
                    HTTPStatus.BAD_REQUEST,
                )
                return {"reserved": False, "response_sent": True}
            product_root_text = str(product_root) if product_root is not None else str(payload.get("productRoot", "")).strip()
            plan = PlanService(store).create_plan(
                user_id=user_id,
                product_root=product_root_text,
                product_names=inputs["product_names"],
                model_names=inputs["model_names"],
                scene_names=inputs["scene_names"],
                estimated_image_count=estimated_image_count,
                unit_price_cents=unit_price_cents,
                reserved_amount_cents=required_amount_cents,
            )
            plan_service = PlanService(store)
            for record_input in _generation_record_inputs(payload, product_root=product_root, package_path=package_path):
                plan_service.add_record(
                    plan.id,
                    user_id=user_id,
                    product_name=record_input["product_name"],
                    style_name=record_input["style_name"],
                    model_name=record_input["model_name"],
                    scene_name=record_input["scene_name"],
                    view=record_input["view"],
                    output_path=record_input["output_path"],
                    status="queued",
                )
            _commit_platform_store(store)
            return {
                "reserved": True,
                "response_sent": False,
                "plan_id": plan.id,
                "billing_user_id": user_id,
                "estimated_image_count": estimated_image_count,
                "billing": {
                    "unit_price_cents": unit_price_cents,
                    "reserved_amount_cents": required_amount_cents,
                },
            }

        def _precheck_generation_billing(
            self,
            payload: dict,
            *,
            product_root: Path | None = None,
            package_path: Path | None = None,
            require_ark_key: bool = False,
        ) -> dict | None:
            if not self._account_mode_enabled():
                return None
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return {"ok": False, "response_sent": True}

            store = _platform_store(state)
            user_id = int(user["id"])
            inputs = _estimate_generation_inputs(payload, product_root=product_root, package_path=package_path)
            estimated_image_count = int(inputs["estimated_image_count"])
            if estimated_image_count <= 0:
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": "INVALID_IMAGE_COUNT"}, HTTPStatus.BAD_REQUEST)
                return {"ok": False, "response_sent": True}
            _rollback_platform_store(store)
            if require_ark_key and not self._generation_api_key(self._generation_provider(payload), user):
                self._send_json(
                    {"ok": False, "error": "当前账号尚未配置所选服务商的密钥，请先配置。"},
                    HTTPStatus.BAD_REQUEST,
                )
                return {"ok": False, "response_sent": True}
            return {"ok": True, "response_sent": False}

        def _login(self, payload: dict) -> None:
            username = str(payload.get("username", "")).strip()
            password = str(payload.get("password", ""))
            lock_seconds = self._login_retry_after_seconds(username)
            if lock_seconds > 0:
                self._send_json(
                    {"ok": False, "error": "too_many_login_attempts", "retry_after_seconds": lock_seconds},
                    HTTPStatus.TOO_MANY_REQUESTS,
                    headers={"Retry-After": str(lock_seconds)},
                )
                return
            store = _platform_store(state)
            operator_account_seen, operator_account = _operator_account_login_result(username, password)
            if operator_account_seen and operator_account is None:
                self._record_failed_login(username)
                self._send_json({"ok": False, "error": "invalid_credentials"}, HTTPStatus.UNAUTHORIZED)
                return
            if operator_account is not None:
                if hasattr(store, "execute"):
                    row = _ensure_postgres_operator_user(store, operator_account)
                    if row.get("status") != "active":
                        _rollback_platform_store(store)
                        self._send_json({"ok": False, "error": "account_disabled"}, HTTPStatus.FORBIDDEN)
                        return
                    store.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (int(row["id"]),))
                    session_id = create_platform_session(store, int(row["id"]))
                    _commit_platform_store(store)
                    self._clear_failed_logins(username)
                    self._send_json(
                        {"ok": True, "user": self._public_user(row)},
                        headers={"Set-Cookie": _session_cookie_value(session_id)},
                    )
                    return
                with state.lock:
                    user = _ensure_local_operator_user(store, operator_account)
                    if user.get("status") != "active":
                        self._send_json({"ok": False, "error": "account_disabled"}, HTTPStatus.FORBIDDEN)
                        return
                    session_id = self._create_session_for_user(user)
                self._clear_failed_logins(username)
                self._send_json(
                    {"ok": True, "user": self._public_user(user)},
                    headers={"Set-Cookie": _session_cookie_value(session_id)},
                )
                return
            if hasattr(store, "execute"):
                row = store.execute(
                    """
                    SELECT id, username, password_hash, role, status, parent_user_id
                    FROM users
                    WHERE username = %s
                    """,
                    (username,),
                ).fetchone()
                if (
                    not row
                    or row.get("status") != "active"
                    or not verify_platform_password(password, str(row.get("password_hash", "")))
                ):
                    _rollback_platform_store(store)
                    self._record_failed_login(username)
                    self._send_json({"ok": False, "error": "invalid_credentials"}, HTTPStatus.UNAUTHORIZED)
                    return
                store.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (int(row["id"]),))
                session_id = create_platform_session(store, int(row["id"]))
                _commit_platform_store(store)
                self._clear_failed_logins(username)
                self._send_json(
                    {"ok": True, "user": self._public_user(row)},
                    headers={"Set-Cookie": _session_cookie_value(session_id)},
                )
                return
            login_failed = False
            with state.lock:
                user = _local_user_by_username(store, username)
                if not user or user.get("status") != "active" or not _verify_password(password, str(user.get("password_hash", ""))):
                    login_failed = True
                else:
                    session_id = self._create_session_for_user(user)
            if login_failed:
                self._record_failed_login(username)
                self._send_json({"ok": False, "error": "invalid_credentials"}, HTTPStatus.UNAUTHORIZED)
                return
            self._clear_failed_logins(username)
            self._send_json(
                {"ok": True, "user": self._public_user(user)},
                headers={"Set-Cookie": _session_cookie_value(session_id)},
            )

        def _login_with_workbench_handoff(self, token: str) -> None:
            payload = _workbench_handoff_payload(token)
            if not payload:
                self._send_json({"ok": False, "error": "invalid_workbench_token"}, HTTPStatus.UNAUTHORIZED)
                return
            account = _operator_account_for_username(str(payload.get("username", "")))
            if account is None:
                self._send_json({"ok": False, "error": "invalid_workbench_token"}, HTTPStatus.UNAUTHORIZED)
                return
            account_modules = _normalized_operator_modules(account.get("modules", []), account.get("role", ""))
            if "ai" not in account_modules:
                self._send_json({"ok": False, "error": "AI_PERMISSION_REQUIRED"}, HTTPStatus.FORBIDDEN)
                return
            operator_account = _operator_account_public_payload(account, str(payload.get("role", "")))
            store = _platform_store(state)
            if hasattr(store, "execute"):
                row = _ensure_postgres_operator_user(store, operator_account)
                if row.get("status") != "active":
                    _rollback_platform_store(store)
                    self._send_json({"ok": False, "error": "account_disabled"}, HTTPStatus.FORBIDDEN)
                    return
                store.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (int(row["id"]),))
                session_id = create_platform_session(store, int(row["id"]))
                _commit_platform_store(store)
            else:
                with state.lock:
                    user = _ensure_local_operator_user(store, operator_account)
                    if user.get("status") != "active":
                        self._send_json({"ok": False, "error": "account_disabled"}, HTTPStatus.FORBIDDEN)
                        return
                    session_id = self._create_session_for_user(user)
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Set-Cookie", _session_cookie_value(session_id))
            self.end_headers()

        def _login_failure_key(self, username: str) -> str:
            return username.strip().casefold()

        def _login_retry_after_seconds(self, username: str) -> int:
            key = self._login_failure_key(username)
            if not key:
                return 0
            now = time.monotonic()
            with state.lock:
                record = state.login_failures.get(key)
                if not record:
                    return 0
                locked_until = float(record.get("locked_until", 0))
                if locked_until <= now:
                    if locked_until > 0:
                        state.login_failures.pop(key, None)
                    return 0
                return max(1, int(locked_until - now))

        def _record_failed_login(self, username: str) -> None:
            key = self._login_failure_key(username)
            if not key:
                return
            now = time.monotonic()
            with state.lock:
                record = state.login_failures.get(key, {"count": 0, "locked_until": 0.0})
                if float(record.get("locked_until", 0)) <= now:
                    record["locked_until"] = 0.0
                count = int(record.get("count", 0)) + 1
                record["count"] = count
                if count >= LOGIN_FAILURE_LIMIT:
                    record["locked_until"] = now + LOGIN_LOCK_SECONDS
                state.login_failures[key] = record

        def _clear_failed_logins(self, username: str) -> None:
            key = self._login_failure_key(username)
            if not key:
                return
            with state.lock:
                state.login_failures.pop(key, None)

        def _logout(self) -> None:
            session_id = self._session_id_from_cookie()
            if session_id:
                store = _platform_store(state)
                if hasattr(store, "execute"):
                    delete_platform_session(store, session_id)
                    _commit_platform_store(store)
                else:
                    with state.lock:
                        store["sessions"].pop(session_id, None)
            self._send_json(
                {"ok": True},
                headers={"Set-Cookie": _session_cookie_value("", clear=True)},
            )

        def _create_session_for_user(self, user: dict) -> str:
            session_id = secrets.token_urlsafe(32)
            _platform_store(state)["sessions"][session_id] = {
                "user_id": user["id"],
                "username": user["username"],
            }
            return session_id

        def _session_id_from_cookie(self) -> str:
            cookie_header = self.headers.get("Cookie", "")
            if not cookie_header:
                return ""
            cookie = SimpleCookie()
            try:
                cookie.load(cookie_header)
            except Exception:  # noqa: BLE001
                return ""
            morsel = cookie.get("pet_session")
            return _session_id_from_cookie_value(morsel.value) if morsel is not None else ""

        def _current_user(self) -> dict | None:
            session_id = self._session_id_from_cookie()
            if not session_id:
                return None
            store = _platform_store(state)
            if hasattr(store, "execute"):
                user = load_platform_session_user(store, session_id)
                _rollback_platform_store(store)
                if user is None or user.status != "active":
                    return None
                return {"id": user.id, "username": user.username, "role": user.role, "status": user.status, "parent_user_id": getattr(user, "parent_user_id", None)}
            with state.lock:
                session = store["sessions"].get(session_id)
                if not session:
                    return None
                user = _local_user_by_id(store, session.get("user_id")) or _local_user_by_username(store, str(session.get("username", "")))
                if not user or user.get("status") != "active":
                    return None
                return user

        def _current_user_ark_api_key(self, user: Mapping[str, object] | None = None) -> str:
            current_user = user if user is not None else self._current_user()
            if self._account_mode_enabled():
                return _account_ark_api_key(state, current_user)
            return _current_ark_api_key(state)

        def _current_user_ark_endpoint_id(self, user: Mapping[str, object] | None = None) -> str:
            current_user = user if user is not None else self._current_user()
            return _account_ark_endpoint_id(state, current_user)

        def _generation_provider(self, payload: dict) -> str:
            user = self._current_user()
            default = _load_account_web_ui_preferences(state.config, user).get("image_provider", "ark")
            return _image_provider(payload.get("provider", default))

        def _generation_model(self, payload: dict, provider: str) -> str:
            # A request without model selection preserves the original account behavior.
            return _resolve_generation_model(provider, payload.get("arkModel", "account"), self._current_user_ark_endpoint_id())

        def _generation_api_key(self, provider: str, user=None) -> str:
            current = user if user is not None else self._current_user()
            if current is None:
                return ""
            row = _account_image_key_row(state, int(current["id"]), provider)
            return str(row.get("api_key", "")).strip() if row else ""

        def _generation_connection(self, provider: str, user=None) -> dict:
            current = user if user is not None else self._current_user()
            row = _account_image_key_row(state, int(current["id"]), provider) if current else None
            base_url = normalize_openai_base_url(str((row or {}).get("base_url") or DEFAULT_OPENAI_BASE_URL)) if provider in {"openai", "openai_official"} else ""
            if provider == "openai_official":
                base_url = DEFAULT_OPENAI_BASE_URL
            return {"api_key": str((row or {}).get("api_key", "")).strip(), "base_url": base_url, "endpoint": openai_images_endpoint(base_url) if provider in {"openai", "openai_official"} else "https://ark.cn-beijing.volces.com/api/v3/images/generations"}

        def _select_image_provider(self, payload: dict) -> None:
            if self._reject_unauthenticated_for_account_mode():
                return
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "请先登录。"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                provider = _image_provider(payload.get("provider"))
                selected_model = _ark_model_choice(payload["arkModel"]) if "arkModel" in payload else None
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            with state.lock:
                updates = {"image_provider": provider}
                if selected_model is not None:
                    updates["image_model"] = selected_model
                _save_account_web_ui_preferences(state.config, user, updates)
            self._send_json({"ok": True, "image_provider_config": _account_image_provider_config(state, user)})

        def _save_image_provider_key(self, payload: dict, *, admin_target: bool = False) -> None:
            if self._reject_unauthenticated_for_account_mode():
                return
            user = self._require_admin_user() if admin_target else self._current_user()
            if user is None:
                return
            try:
                provider = _image_provider(payload.get("provider"))
                target_id = int(payload.get("userId")) if admin_target else int(user["id"])
                if not isinstance(payload.get("apiKey", ""), str):
                    raise ValueError("请填写有效的密钥。")
                key = str(payload.get("apiKey", "")).strip()
                if key and any(c.isspace() for c in key):
                    raise ValueError("请填写完整的密钥。")
            except (TypeError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            store = _platform_store(state)
            if admin_target:
                allowed = AccountService(store).can_manage_account(int(user["id"]), target_id)
                _rollback_platform_store(store)
                if not allowed:
                    self._send_json({"ok": False, "error": "无权设置这个账号的密钥。"}, HTTPStatus.FORBIDDEN)
                    return
            previous = _account_image_key_row(state, target_id, provider) or {}
            provided_key = bool(key)
            if not key:
                key = str(previous.get("api_key", "")).strip()
            if not key:
                self._send_json({"ok": False, "error": "请填写完整的密钥。"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                base_url = normalize_openai_base_url(str(payload.get("baseUrl", previous.get("base_url", DEFAULT_OPENAI_BASE_URL)))) if provider in {"openai", "openai_official"} else ""
                if provider == "openai_official":
                    if base_url != DEFAULT_OPENAI_BASE_URL:
                        raise ValueError("OpenAI 官方通道仅支持官方地址。")
                    base_url = DEFAULT_OPENAI_BASE_URL
                if provider in {"openai", "openai_official"} and not provided_key:
                    previous_base_url = normalize_openai_base_url(str(previous.get("base_url") or DEFAULT_OPENAI_BASE_URL))
                    if base_url != previous_base_url:
                        raise ValueError("修改接口地址时必须重新填写新的 API Key。")
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            validation = validate_openai_api_key(key, base_url) if provider in {"openai", "openai_official"} else _validate_ark_api_key(key)
            if not validation.get("ok"):
                self._send_json({"ok": False, "error": validation["message"], "validation": validation}, HTTPStatus.BAD_REQUEST)
                return
            note = str(payload.get("note", "")).strip()
            if hasattr(store, "execute"):
                if provider in {"openai", "openai_official"}:
                    store.execute("INSERT INTO account_image_keys (user_id, provider, api_key, base_url, note, updated_by) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (user_id, provider) DO UPDATE SET api_key=EXCLUDED.api_key, base_url=EXCLUDED.base_url, note=EXCLUDED.note, updated_by=EXCLUDED.updated_by, updated_at=now()", (target_id, provider, key, base_url, note, int(user["id"])))
                else:
                    previous = _account_ark_key_row(state, target_id) or {}
                    store.execute("INSERT INTO account_ark_keys (user_id, api_key, split_item_id, note, updated_by) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET api_key=EXCLUDED.api_key, split_item_id=EXCLUDED.split_item_id, note=EXCLUDED.note, updated_by=EXCLUDED.updated_by, updated_at=now()", (target_id, key, str(payload.get("splitItemId", previous.get("split_item_id", ""))), note, int(user["id"])))
                _commit_platform_store(store)
            else:
                with state.lock:
                    row = {"api_key": key, "note": note, "updated_by": int(user["id"]), "updated_at": datetime.now().isoformat()}
                    if provider == "ark":
                        row["split_item_id"] = str(payload.get("splitItemId", ""))
                        _local_account_ark_keys(store)[target_id] = row
                    else:
                        row["base_url"] = base_url
                        store.setdefault("account_image_keys", {})[(target_id, provider)] = row
            target = {"id": target_id}
            self._send_json({"ok": True, "validation": validation, "binding": _public_account_ark_key_binding(_account_image_key_row(state, target_id, provider)), "image_provider_config": _account_image_provider_config(state, target)})

        def _save_consumption_warning_line(self, payload: dict) -> None:
            admin = self._require_admin_user()
            if admin is None:
                return
            try:
                user_id = int(payload.get("userId"))
                amount_cents = int(payload.get("amountCents"))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "INVALID_WARNING_LINE"}, HTTPStatus.BAD_REQUEST)
                return
            if amount_cents <= 0:
                self._send_json({"ok": False, "error": "预警线必须大于 0。"}, HTTPStatus.BAD_REQUEST)
                return
            store = _platform_store(state)
            if not AccountService(store).can_manage_account(int(admin["id"]), user_id):
                _rollback_platform_store(store)
                self._send_json({"ok": False, "error": "TARGET_ACCOUNT_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                return
            _rollback_platform_store(store)
            settings = _save_consumption_warning_line(state, user_id, amount_cents)
            self._send_json({"ok": True, "daily_warning_cents": settings["daily_warning_cents"]})

        def _public_user(self, user) -> dict:
            store = _platform_store(state)
            user_id = int(user.id if hasattr(user, "id") else user["id"])
            if hasattr(store, "execute"):
                _rollback_platform_store(store)
                username = user.username if hasattr(user, "username") else user["username"]
                role = user.role if hasattr(user, "role") else user["role"]
                status = user.status if hasattr(user, "status") else user["status"]
                parent_user_id = getattr(user, "parent_user_id", None) if hasattr(user, "parent_user_id") else user.get("parent_user_id")
                return {
                    "id": user_id,
                    "username": username,
                    "role": role,
                    "status": status,
                    "parent_user_id": parent_user_id,
                }
            return {
                "id": user_id,
                "username": user.username if hasattr(user, "username") else user["username"],
                "role": user.role if hasattr(user, "role") else user["role"],
                "status": user.status if hasattr(user, "status") else user["status"],
                "parent_user_id": getattr(user, "parent_user_id", None) if hasattr(user, "parent_user_id") else user.get("parent_user_id"),
            }

        def _admin_accounts_payload(self, admin_user_id: int | None = None) -> list[dict]:
            store = _platform_store(state)
            if hasattr(store, "execute"):
                where_clause = ""
                params: tuple[object, ...] = ()
                if admin_user_id is not None:
                    where_clause = """
                    WHERE users.id = %s
                       OR users.parent_user_id = %s
                       OR (
                            users.parent_user_id IS NULL
                            AND users.role <> 'admin'
                            AND %s = (SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1)
                       )
                    """
                    params = (admin_user_id, admin_user_id, admin_user_id)
                rows = store.execute(
                    f"""
                    SELECT users.id,
                           users.username,
                           users.role,
                           users.status,
                           users.parent_user_id,
                           users.last_login_at,
                           account_ark_keys.api_key AS ark_api_key,
                           account_ark_keys.split_item_id AS ark_split_item_id,
                           account_ark_keys.note AS ark_note,
                           account_ark_keys.updated_at AS ark_updated_at
                    FROM users
                    LEFT JOIN account_ark_keys ON account_ark_keys.user_id = users.id
                    {where_clause}
                    ORDER BY users.id
                    """,
                    params,
                ).fetchall()
                _rollback_platform_store(store)
                return [
                    {
                        "id": int(row["id"]),
                        "username": str(row["username"]),
                        "role": str(row["role"]),
                        "status": str(row["status"]),
                        "parent_user_id": row["parent_user_id"],
                        "last_login_at": self._json_time(row.get("last_login_at")),
                        "image_provider_config": _account_image_provider_config(state, {"id": int(row["id"])}),
                        "ark_key_binding": _public_account_ark_key_binding(
                            {
                                "api_key": row.get("ark_api_key") or "",
                                "split_item_id": row.get("ark_split_item_id") or "",
                                "note": row.get("ark_note") or "",
                                "updated_at": self._json_time(row.get("ark_updated_at")),
                            }
                        ),
                    }
                    for row in rows
                ]
            return [
                {
                    "id": user["id"],
                    "username": user["username"],
                    "role": user["role"],
                    "status": user["status"],
                    "parent_user_id": user.get("parent_user_id"),
                    "last_login_at": self._json_time(user.get("last_login_at")),
                    "image_provider_config": _account_image_provider_config(state, user),
                    "ark_key_binding": _public_account_ark_key_binding(_local_account_ark_keys(store).get(int(user["id"]))),
                }
                for user in sorted(store["users"].values(), key=lambda item: int(item["id"]))
            ]

        def _admin_accounts_payload_for_user(self, admin_user_id: int) -> list[dict]:
            if hasattr(_platform_store(state), "execute"):
                return self._admin_accounts_payload(admin_user_id=admin_user_id)
            store = _platform_store(state)
            accounts = AccountService(store)
            visible = [account for account in self._admin_accounts_payload() if accounts.can_manage_account(admin_user_id, int(account["id"]))]
            _rollback_platform_store(store)
            return visible

        def _fake_main_admin_id(self) -> int | None:
            store = _platform_store(state)
            admin_ids = [int(user["id"]) for user in store["users"].values() if user.get("role") == "admin"]
            return min(admin_ids) if admin_ids else None

        def _account_name_map(self, accounts: list[dict] | None = None) -> dict[int, str]:
            return {int(account["id"]): str(account["username"]) for account in (accounts if accounts is not None else self._admin_accounts_payload())}

        def _with_account_names(self, rows: list[dict], account_names: dict[int, str]) -> list[dict]:
            return [
                {
                    **row,
                    "username": account_names.get(int(row.get("user_id", 0)), ""),
                }
                for row in rows
            ]

        def _filter_rows_for_admin_scope(self, rows: list[dict], admin_user_id: int) -> list[dict]:
            store = _platform_store(state)
            accounts = AccountService(store)
            filtered = [row for row in rows if accounts.can_manage_account(admin_user_id, int(row.get("user_id", 0)))]
            _rollback_platform_store(store)
            return filtered

        def _filter_plans_for_admin_scope(self, plans: list, admin_user_id: int) -> list:
            store = _platform_store(state)
            accounts = AccountService(store)
            filtered = [plan for plan in plans if accounts.can_manage_account(admin_user_id, int(plan.user_id))]
            _rollback_platform_store(store)
            return filtered

        def _create_model_preset(self) -> None:
            try:
                fields, files = self._read_form_data()
                if not files:
                    raise ValueError("至少上传 1 张模特锚点图")
                reference_image = (
                    files.get("standingFront")
                    or files.get("sittingFront")
                    or files.get("front")
                    or next(iter(files.values()))
                )
                preset = state.service.create_model_preset(
                    state.config,
                    model_name=fields.get("modelName", ""),
                    species=fields.get("species", "dog"),
                    breed=fields.get("breed", ""),
                    note=fields.get("note", ""),
                    reference_image=reference_image,
                    back_image=files.get("back"),
                    side_image=files.get("side"),
                    standing_front_image=files.get("standingFront"),
                    standing_side_image=files.get("standingSide"),
                    sitting_front_image=files.get("sittingFront"),
                    sitting_side_image=files.get("sittingSide"),
                    sitting_back_image=files.get("sittingBack"),
                    overwrite=True,
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "preset": {"id": preset.model_id}, "libraries": scan_asset_libraries(state.config)})

        def _save_ark_key(self, payload: dict) -> None:
            api_key = str(payload.get("apiKey", "")).strip()
            endpoint = str(payload.get("endpoint", "https://ark.cn-beijing.volces.com/api/v3/images/generations")).strip()
            skip_remote_check = bool(payload.get("skipRemoteCheck", False))
            if not api_key:
                self._send_json({"ok": False, "error": "请填写出图密钥。"}, HTTPStatus.BAD_REQUEST)
                return
            if self._reject_non_admin_for_account_mode():
                return
            env_path = _ark_env_path(state)
            validation = {"ok": True, "status": "verified", "message": "密钥已保存。"} if skip_remote_check else _validate_ark_api_key(api_key, endpoint)
            if validation["ok"]:
                _write_env_value(env_path, "ARK_API_KEY", api_key)
                os.environ["ARK_API_KEY"] = api_key
            readiness = _ark_readiness_payload(state)
            readiness["status"] = validation["status"]
            readiness["message"] = validation["message"]
            self._send_json(
                {
                    "ok": validation["ok"],
                    "ark_readiness": readiness,
                    "validation": validation,
                    "env_path": str(env_path),
                    "error": "" if validation["ok"] else validation["message"],
                },
                HTTPStatus.OK if validation["ok"] else HTTPStatus.BAD_REQUEST,
            )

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
            files: dict[str, Path] = {}
            user = None
            try:
                fields, files = self._read_form_data()
                user = self._current_user()
                is_manager_upload = (
                    self._account_mode_enabled()
                    and user is not None
                    and str(user.get("role", "")) != "admin"
                )
                if is_manager_upload:
                    access_scope = "exclusive"
                    owner_user_id = int(user["id"])
                    owner_username = str(user.get("username", "")).strip()
                    assignment_source = "owner"
                    if not owner_username:
                        raise ValueError("当前店长账号信息不完整，请重新登录。")
                else:
                    access_scope = str(fields.get("accessScope", "")).strip()
                    if not access_scope and not self._account_mode_enabled():
                        access_scope = "shared"
                    owner_user_id = None
                    owner_username = ""
                    assignment_source = "admin"
                    if access_scope == "exclusive":
                        owner_user_id = int(str(fields.get("ownerUserId", "")).strip())
                        account = next(
                            (
                                item
                                for item in self._admin_accounts_payload()
                                if int(item.get("id", 0)) == owner_user_id
                                and str(item.get("role", "")) != "admin"
                                and str(item.get("status", "")) == "active"
                            ),
                            None,
                        )
                        if account is None:
                            raise ValueError("请选择有效的店长账号。")
                        owner_username = str(account["username"])
                    elif access_scope != "shared":
                        raise ValueError("请选择场景权限：共用或指定店长。")
                preset, access = state.service.create_scene_preset_with_access(
                    state.config,
                    scene_name=fields.get("sceneName", ""),
                    category=fields.get("category", ""),
                    note=fields.get("note", ""),
                    image_paths=[files["sceneImage"]],
                    access_scope=access_scope,
                    owner_user_id=owner_user_id,
                    owner_username=owner_username,
                    assignment_source=assignment_source,
                    default_model_breed=fields.get("defaultModelBreed", ""),
                )
            except PermissionError:
                self._send_json({"ok": False, "error": "场景暂时无法保存，请联系管理员处理。"}, HTTPStatus.BAD_REQUEST)
                return
            except ValueError as exc:
                message = str(exc)
                if message.startswith("Scene already exists:"):
                    message = "同名场景已存在，请在场景库搜索查看，或使用其他名称。"
                elif message.startswith(("Unsupported scene image format:", "Invalid scene image:")):
                    message = "请选择有效的 PNG、JPG 或 WebP 场景图片。"
                elif message.startswith("Scene name is required"):
                    message = "请填写场景名称。"
                elif not any("\u4e00" <= char <= "\u9fff" for char in message):
                    message = "场景资料不完整，请检查名称、图片和所属后重试。"
                self._send_json({"ok": False, "error": message}, HTTPStatus.BAD_REQUEST)
                return
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": "新增未完成，请先刷新场景库确认是否已保存。"}, HTTPStatus.BAD_REQUEST)
                return
            finally:
                for temp_path in files.values():
                    try:
                        temp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            libraries = self._scene_libraries_for_user(scan_asset_libraries(state.config), user)
            if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                libraries = _public_asset_libraries(libraries)
            self._send_json({"ok": True, "preset": {"id": preset.scene_id, **access}, "libraries": libraries})

        def _delete_scene_preset(self, payload: dict) -> None:
            user = self._current_user()
            if self._account_mode_enabled() and user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return
            scene_id = str(payload.get("sceneId", "")).strip()
            if not scene_id:
                self._send_json({"ok": False, "error": "sceneId is required"}, HTTPStatus.BAD_REQUEST)
                return
            scenes = scan_asset_libraries(state.config).get("scenes", [])
            entry = scene_entry(state.config.scene_library_path, scene_id, scenes, self._admin_accounts_payload())
            if not entry:
                self._send_json({"ok": False, "error": f"scene not found: {scene_id}"}, HTTPStatus.BAD_REQUEST)
                return
            is_admin = user is None or str(user.get("role", "")) == "admin"
            permanent = not is_admin
            if permanent and not can_permanently_delete_scene(entry, user):
                self._send_json({"ok": False, "error": "只能永久删除自己的专属场景。"}, HTTPStatus.FORBIDDEN)
                return
            deleted = (
                state.service.delete_scene_preset(state.config, scene_id)
                if is_admin
                else state.service.permanently_delete_scene_preset(state.config, scene_id)
            )
            if not deleted:
                self._send_json({"ok": False, "error": f"scene not found: {scene_id}"}, HTTPStatus.BAD_REQUEST)
                return
            remove_scene_access(state.config.scene_library_path, scene_id)
            libraries = self._scene_libraries_for_user(scan_asset_libraries(state.config), user)
            if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                libraries = _public_asset_libraries(libraries)
            self._send_json({"ok": True, "permanent": permanent, "libraries": libraries})

        def _update_prompt(self, payload: dict) -> None:
            kind = str(payload.get("kind", ""))
            asset_id = str(payload.get("id") or payload.get("assetId") or "")
            positive_prompt = str(payload.get("positivePrompt", ""))
            negative_prompt = str(payload.get("negativePrompt", ""))
            note = str(payload.get("note", ""))
            display_name = str(payload.get("displayName", ""))
            if kind not in {"model", "scene"} or not asset_id:
                self._send_json({"ok": False, "error": "kind and id are required"}, HTTPStatus.BAD_REQUEST)
                return
            if kind == "model":
                self._send_json(
                    {"ok": False, "error": "网页修改模特 Prompt 已关闭，模特预设统一通过系统代码维护并部署。"},
                    HTTPStatus.FORBIDDEN,
                )
                return
            try:
                state.service.update_scene_prompt(
                    state.config,
                    scene_id=asset_id,
                    positive_prompt=positive_prompt,
                    negative_prompt=negative_prompt,
                    note=note,
                    label=display_name,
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
            if self._reject_forbidden_product_root(batch_root):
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

        def _save_product_root_preference(self, payload: dict) -> None:
            if self._reject_non_admin_for_account_mode():
                return
            product_root = str(payload.get("productRoot", "")).strip()
            if not product_root:
                self._send_json({"ok": False, "error": "productRoot is required"}, HTTPStatus.BAD_REQUEST)
                return
            updates = {"product_root": str(Path(product_root).expanduser())}
            output_root = str(payload.get("outputRoot", "")).strip()
            if output_root:
                updates["output_root"] = str(Path(output_root).expanduser())
            preferences = _save_account_web_ui_preferences(state.config, self._current_user(), updates)
            self._send_json({"ok": True, "preferences": preferences})

        def _upload_product_folder(self) -> None:
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                fields, files = self._read_form_data()
                if not files:
                    raise ValueError("请先选择产品素材文件夹")
                product_name = _safe_storage_segment(fields.get("productName", ""), "未命名产品")
                target_root = _account_product_upload_root(state.config, user)
                saved = 0
                saved_products: set[str] = set()
                for field_name, temp_path in files.items():
                    try:
                        relative = _safe_relative_upload_path(
                            fields.get(f"relative_{field_name}", ""),
                            product_name,
                            temp_path.name,
                        )
                        if relative is None:
                            continue
                        target = target_root / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(temp_path, target)
                        saved += 1
                        if relative.parts:
                            saved_products.add(relative.parts[0])
                    finally:
                        try:
                            temp_path.unlink()
                        except OSError:
                            pass
                if saved <= 0:
                    raise ValueError("没有找到可上传的图片文件")
                preferences = _save_account_web_ui_preferences(state.config, user, {"product_root": str(target_root)})
                self._send_json(
                    {
                        "ok": True,
                        "product_root": str(target_root),
                        "uploaded_count": saved,
                        "product_count": len(saved_products) or 1,
                        "retention_days": TEMPORARY_FILE_RETENTION_DAYS,
                        "preferences": preferences,
                        "uploads": _product_upload_items(state.config, user),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def _delete_product_upload(self, payload: dict) -> None:
            user = self._current_user()
            if user is None:
                self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                return
            product_name = _safe_storage_segment(str(payload.get("productName", "")), "")
            raw_product_path = str(payload.get("productPath", "")).strip()
            if not product_name and not raw_product_path:
                self._send_json({"ok": False, "error": "productName is required"}, HTTPStatus.BAD_REQUEST)
                return
            accounts = self._admin_accounts_payload_for_user(int(user["id"])) if user.get("role") == "admin" else None
            roots = _account_product_upload_roots_for_user(state.config, user, accounts=accounts)
            deleted = False
            candidate_dirs: list[Path] = []
            if raw_product_path:
                candidate_dirs.append(Path(raw_product_path).expanduser())
            if product_name:
                candidate_dirs.extend(root / product_name for root in roots)
            for product_dir in candidate_dirs:
                matched_root = next((root for root in roots if _is_path_inside(product_dir, root)), None)
                if matched_root is None:
                    self._send_json({"ok": False, "error": "UPLOAD_PATH_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                    return
                if not product_dir.exists():
                    continue
                if not product_dir.is_dir():
                    self._send_json({"ok": False, "error": "UPLOAD_PATH_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                    return
                shutil.rmtree(product_dir)
                deleted = True
                break
            if not deleted:
                self._send_json({"ok": False, "error": f"product upload not found: {product_name}"}, HTTPStatus.NOT_FOUND)
                return
            preferences = _save_account_web_ui_preferences(state.config, user, {"product_root": str(_account_product_upload_root(state.config, user))})
            self._send_json(
                {
                    "ok": True,
                    "deleted_product": product_name,
                    "product_root": str(_account_product_upload_root(state.config, user)),
                    "preferences": preferences,
                    "uploads": _product_upload_items(state.config, user, accounts=accounts),
                }
            )

        def _batch_preflight(self, payload: dict) -> None:
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            model = str(payload.get("model", ""))
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            if self._reject_forbidden_scenes(scenes):
                return
            try:
                prepared_root = prepare_web_batch_root(
                    batch_root,
                    state.config.log_root.parent / "web_prepared_inputs" / _new_imagegen_task_id("preflight"),
                    use_visual_classifier=False,
                    visual_overrides_existing=False,
                    visual_target_products=None,
                    use_subject_pair_classifier=False,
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

        def _account_imagegen_quota(self, user: Mapping[str, object] | None) -> dict:
            task_dir = _imagegen_task_dir(state.config)
            active: list[dict] = []
            if task_dir.exists() and task_dir.is_dir():
                for path in task_dir.glob("*.json"):
                    if path.name.endswith(".ark_result.json"):
                        continue
                    try:
                        record = json.loads(path.read_text(encoding="utf-8"))
                    except Exception:  # noqa: BLE001
                        continue
                    if not isinstance(record, dict):
                        continue
                    if not str(record.get("task_id", "")).strip() or not str(record.get("package_path", "")).strip():
                        continue
                    if bool(record.get("hidden_from_task_list")):
                        continue
                    package_path = Path(str(record.get("package_path", ""))).expanduser()
                    if not package_path.exists() or not package_path.is_file():
                        continue
                    active.append(record)
            if self._account_mode_enabled() and user is not None:
                uid = user.get("id")
                uname = str(user.get("username") or "").strip()
                count = sum(
                    1
                    for r in active
                    if (uid is not None and r.get("account_user_id") == uid)
                    or (uname and str(r.get("account_username") or "").strip() == uname)
                )
            else:
                count = len(active)
            limit = int(os.environ.get("PET_IMAGE_QUOTA_LIMIT", IMAGEGEN_ACCOUNT_QUOTA_LIMIT))
            return {
                "count": count,
                "limit": limit,
                "retention_days": IMAGEGEN_RETENTION_DAYS,
                "reached": count >= limit,
            }

        def _reject_if_imagegen_quota_reached(
            self,
            user: Mapping[str, object] | None,
            *,
            cleanup_path: Path | None = None,
        ) -> bool:
            quota = self._account_imagegen_quota(user)
            if not quota["reached"]:
                return False
            if cleanup_path is not None:
                cleanup_path.unlink(missing_ok=True)
            self._send_json(
                {
                    "ok": False,
                    "code": "IMAGEGEN_QUOTA_REACHED",
                    "quota": quota,
                    "error": f"当前作品已达上限（{quota['limit']}组），请马上下载之前的作品，然后删除；要出新品请先删掉旧作品。",
                },
                HTTPStatus.CONFLICT,
            )
            return True

        def _export_imagegen_batch(self, payload: dict) -> None:
            current_user = self._current_user()
            if self._reject_if_imagegen_quota_reached(current_user):
                return
            scenes = [str(scene) for scene in payload.get("scenes", []) if str(scene).strip()]
            if self._reject_forbidden_scenes(scenes):
                return
            batch_root = Path(str(payload.get("productRoot", ""))).expanduser()
            if self._reject_forbidden_product_root(batch_root):
                return
            model = str(payload.get("model", ""))
            models = [str(item).strip() for item in payload.get("models", []) if str(item).strip()]
            if model.strip() and model.strip() not in models:
                models.insert(0, model.strip())
            views = _payload_output_views(payload)
            selected_products = [str(product) for product in payload.get("selectedProducts", []) if str(product).strip()]
            engine = "ark"
            provider = self._generation_provider(payload)
            provider_connection = self._generation_connection(provider)
            provider_model = self._generation_model(payload, provider)
            ark_size = str(payload.get("arkSize", "")).strip() or "2048x2048"
            aspect_ratio = str(payload.get("aspectRatio", "")).strip() or ""
            prompt_version = normalize_prompt_version(payload.get("promptVersion") or "v6.0")
            billing_precheck = self._precheck_generation_billing(payload, product_root=batch_root, require_ark_key=True)
            if billing_precheck is not None and billing_precheck.get("response_sent"):
                return
            try:
                task_id = _new_imagegen_task_id(engine)
                current_user = self._current_user()
                if self._account_mode_enabled() and current_user is not None:
                    output_root = _account_output_root(state.config, current_user, task_id)
                else:
                    output_root_text = str(payload.get("outputRoot", "")).strip()
                    output_root = Path(output_root_text).expanduser() if output_root_text else None
                    if self._reject_forbidden_output_root(output_root):
                        return
                prepared_root = prepare_web_batch_root(
                    batch_root,
                    state.config.log_root.parent / "web_prepared_inputs" / task_id,
                    selected_products=selected_products,
                    use_visual_classifier=False,
                    visual_overrides_existing=False,
                    visual_target_products=set(selected_products) if selected_products else None,
                    use_subject_pair_classifier=False,
                )
                final_package_path = _imagegen_task_dir(state.config) / f"{task_id}.jsonl"
                package_path = final_package_path.with_suffix(".pending")
                package_path = state.service.export_imagegen_batch_job_package(
                    state.config,
                    batch_root=prepared_root,
                    selection=RenderSelection(model_breed=model, model_breeds=models, scene_names=scenes, allow_scene_aliases=True),
                    output_path=package_path,
                    output_root=output_root,
                    selected_products=selected_products,
                    output_size=ark_size,
                    aspect_ratio=aspect_ratio,
                    views=views,
                    prompt_version=prompt_version,
                )
                batch_limit = _max_images_per_batch()
                batch_rows = _read_jsonl(package_path)
                if len(batch_rows) > batch_limit:
                    package_path.unlink(missing_ok=True)
                    self._send_json(
                        {
                            "ok": False,
                            "error": f"单次生成任务最多支持 {batch_limit} 张图片，当前共 {len(batch_rows)} 张，请分批提交",
                            "code": "BATCH_LIMIT_EXCEEDED",
                        },
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                with state.generation_submit_lock:
                    if self._reject_if_imagegen_quota_reached(current_user, cleanup_path=package_path):
                        return
                    duplicate = _recent_duplicate_generation(
                        state,
                        package_path,
                        int(current_user["id"]) if current_user is not None else None,
                        provider=provider,
                        generation_model=provider_model,
                    )
                    if duplicate is not None:
                        package_path.unlink(missing_ok=True)
                        self._send_json(
                            {
                                "ok": False,
                                "error": "相同商品、模特、场景和视角在 15 分钟内已经提交。请先查看原任务，系统不会重复请求生成。",
                                "code": "DUPLICATE_GENERATION_PROTECTED",
                                "original_task_id": duplicate["task_id"],
                                "remaining_seconds": duplicate["remaining_seconds"],
                            },
                            HTTPStatus.CONFLICT,
                        )
                        return
                    package_path.replace(final_package_path)
                    package_path = final_package_path
                    reservation = self._reserve_generation_balance(payload, package_path=package_path, require_ark_key=True)
                    if reservation is not None and reservation.get("response_sent"):
                        return
                    status = _status_for_imagegen_task(state, package_path, engine)
                    task = _write_imagegen_task_record(
                        state,
                        task_id=task_id,
                        engine=engine,
                        generation_model=provider_model,
                        provider=provider,
                        provider_base_url=provider_connection["base_url"],
                        package_path=package_path,
                        selected_products=selected_products,
                        model=model,
                        models=models,
                        scenes=scenes,
                        output_root=output_root,
                        status=status,
                        billing_metadata=reservation,
                        provider_endpoint_id=provider_model,
                        prompt_version=prompt_version,
                    )
                    ark_run = None
                    ark_run = _start_ark_imagegen_background(
                        state,
                        package_path,
                        model=provider_model,
                        provider=provider,
                        api_key=provider_connection["api_key"],
                        endpoint=provider_connection["endpoint"],
                        size=ark_size,
                    )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "task": self._visible_imagegen_task_record(task),
                    "tasks": self._visible_imagegen_tasks(),
                    **self._package_response_fields(package_path, task=task),
                    "status": self._visible_imagegen_status(status),
                    "ark_run": ark_run,
                    **({"plan_id": reservation["plan_id"], "billing": reservation["billing"]} if reservation else {}),
                }
            )

        def _visible_imagegen_task_record(self, record: dict | None) -> dict | None:
            if record is None:
                return None
            visible = _visible_imagegen_task_records(
                [record],
                self._current_user(),
                account_mode_enabled=self._account_mode_enabled(),
                can_manage_user=self._admin_can_manage_user,
            )
            return visible[0] if visible else None

        def _visible_imagegen_status(self, status: dict) -> dict:
            user = self._current_user()
            if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                return _public_imagegen_status(status)
            return status

        def _visible_imagegen_summary(self, summary: dict) -> dict:
            user = self._current_user()
            if self._account_mode_enabled() and user is not None and user.get("role") != "admin":
                return _public_imagegen_summary(summary)
            return summary

        def _imagegen_batch_status(self, payload: dict) -> None:
            package_path = self._package_path_from_payload(payload)
            if package_path is None:
                return
            if self._reject_forbidden_imagegen_package(package_path):
                return
            if not package_path.exists():
                self._send_json(
                    {
                        "ok": False,
                        "error": "这条任务的出图记录已过期或被服务器清理，不能刷新审核状态。",
                        "code": "IMAGEGEN_TASK_EXPIRED",
                    },
                    HTTPStatus.GONE,
                )
                return
            try:
                status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, _engine_for_imagegen_package(state, package_path)))
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "status": self._visible_imagegen_status(status), "tasks": self._visible_imagegen_tasks()})

        def _run_ark_imagegen_batch(self, payload: dict) -> None:
            if self._reject_unauthenticated_for_account_mode():
                return
            package_path = self._package_path_from_payload(payload)
            if package_path is None:
                return
            if _imagegen_task_record_path_for_package(state, package_path) is not None:
                self._send_json(
                    {
                        "ok": False,
                        "error": "系统不再直接补发缺图。请重新建立一条任务，原异常任务会继续保留供管理员追查。",
                        "code": "DIRECT_RETRY_DISABLED",
                    },
                    HTTPStatus.GONE,
                )
                return
            provider = self._generation_provider(payload)
            provider_connection = self._generation_connection(provider)
            payload = {**payload, "provider": provider}
            model = self._generation_model(payload, provider)
            endpoint = str(payload.get("endpoint", "https://ark.cn-beijing.volces.com/api/v3/images/generations")).strip()
            size = str(payload.get("size", "2048x2048")).strip()
            if self._reject_forbidden_existing_imagegen_package(package_path):
                return
            try:
                package_key = str(package_path.expanduser().resolve())
                with state.lock:
                    already_running = package_key in state.ark_running_packages
                if already_running:
                    status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, "ark"))
                    self._send_json(
                        {
                            "ok": True,
                            "started": False,
                            "already_running": True,
                            "message": "AI 生图任务已在后台运行。",
                            "summary": {"generated": 0, "failed": 0},
                            "status": self._visible_imagegen_status(status),
                            "tasks": self._visible_imagegen_tasks(),
                        }
                    )
                    return
                current_status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, "ark"))
                current_total = int(current_status.get("total") or 0)
                current_missing = int(current_status.get("missing_outputs") or 0)
                if current_total > 0 and current_missing <= 0:
                    self._send_json(
                        {
                            "ok": True,
                            "started": False,
                            "already_running": False,
                            "message": "这条任务已经没有未落图，不会重复请求火山生成。",
                            "summary": {"generated": 0, "failed": 0, "skipped_existing": current_total},
                            "status": self._visible_imagegen_status(current_status),
                            "tasks": self._visible_imagegen_tasks(),
                        }
                    )
                    return
                reservation = self._reserve_generation_balance(payload, package_path=package_path, require_ark_key=True)
                if reservation is not None and reservation.get("response_sent"):
                    return
                task = None
                if reservation and not _attach_imagegen_task_billing_metadata(state, package_path, reservation):
                    inputs = _estimate_generation_inputs(payload, package_path=package_path)
                    status = _status_for_imagegen_task(state, package_path, "ark")
                    task = _write_imagegen_task_record(
                        state,
                        task_id=_new_imagegen_task_id("ark"),
                        engine="ark",
                        generation_model=model,
                        provider=provider,
                        provider_base_url=provider_connection["base_url"],
                        package_path=package_path,
                        selected_products=inputs["product_names"],
                        model=model,
                        models=inputs["model_names"],
                        scenes=inputs["scene_names"],
                        output_root=None,
                        status=status,
                        billing_metadata=reservation,
                        provider_endpoint_id=model,
                    )
                run_state = _start_ark_imagegen_background(
                    state,
                    package_path,
                    model=model,
                    provider=provider,
                    api_key=provider_connection["api_key"],
                    endpoint=provider_connection["endpoint"],
                    size=size,
                )
                status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, "ark"))
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    **run_state,
                    "summary": {"generated": 0, "failed": 0},
                    "status": self._visible_imagegen_status(status),
                    "tasks": self._visible_imagegen_tasks(),
                    **({"task": self._visible_imagegen_task_record(task)} if task else {}),
                    **({"plan_id": reservation["plan_id"], "billing": reservation["billing"]} if reservation else {}),
                }
            )

        def _select_directory(self, payload: dict) -> None:
            prompt = str(payload.get("prompt", "选择文件夹")).strip() or "选择文件夹"
            current_path = Path(str(payload.get("currentPath", ""))).expanduser()
            try:
                selected_path = _choose_directory_with_macos_dialog(prompt, current_path)
            except subprocess.CalledProcessError as exc:
                if _is_macos_dialog_cancel(exc):
                    self._send_json({"ok": True, "path": ""})
                    return
                self._send_json({"ok": False, "error": exc.stderr.strip() or str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            except TimeoutError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.REQUEST_TIMEOUT)
                return
            self._send_json({"ok": True, "path": selected_path})

        def _list_directories(self, payload: dict) -> None:
            if self._reject_non_admin_for_account_mode():
                return
            requested = Path(str(payload.get("path", "") or Path.home())).expanduser()
            current = requested if requested.exists() and requested.is_dir() else Path.home()
            try:
                entries = [
                    item
                    for item in current.iterdir()
                    if item.is_dir() and not item.name.startswith(".")
                ]
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": f"无法读取文件夹：{exc}"}, HTTPStatus.BAD_REQUEST)
                return
            shortcuts = [
                ("个人目录", Path.home()),
                ("桌面", Path.home() / "Desktop"),
                ("文档", Path.home() / "Documents"),
                ("下载", Path.home() / "Downloads"),
                ("项目目录", Path.cwd()),
            ]
            self._send_json(
                {
                    "ok": True,
                    "path": str(current),
                    "parent": str(current.parent) if current.parent != current else "",
                    "entries": [
                        {"name": item.name, "path": str(item)}
                        for item in sorted(entries, key=lambda path: path.name.lower())[:500]
                    ],
                    "shortcuts": [
                        {"name": name, "path": str(path)}
                        for name, path in shortcuts
                        if path.exists() and path.is_dir()
                    ],
                }
            )

        def _cancel_imagegen_batch(self, payload: dict) -> None:
            package_path = self._package_path_from_payload(payload)
            if package_path is None:
                return
            if self._reject_forbidden_imagegen_package(package_path):
                return
            try:
                package_path.parent.mkdir(parents=True, exist_ok=True)
                if not package_path.exists():
                    package_path.write_text("", encoding="utf-8")
                package_key = str(package_path.expanduser())
                with state.lock:
                    running = package_key in state.ark_running_packages
                    if running:
                        state.ark_cancel_requested.add(package_key)
                status = _status_for_imagegen_task(state, package_path, _engine_for_imagegen_package(state, package_path))
                status["cancel_requested"] = running
                if not running:
                    status["cancelled"] = True
                status = _persist_imagegen_task_status(state, package_path, status)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            message = "已请求停止后台AI 生图任务；当前正在请求中的图片可能会完成，后续图片不会继续。" if running else "当前没有运行中的后台任务，已停止界面跟踪。"
            self._send_json({"ok": True, "status": self._visible_imagegen_status(status), "message": message})

        def _delete_imagegen_task(self, payload: dict) -> None:
            user = self._current_user()
            task_id = str(payload.get("taskId", ""))
            if self._account_mode_enabled():
                if user is None:
                    self._send_json({"ok": False, "error": "login_required"}, HTTPStatus.UNAUTHORIZED)
                    return
                if user.get("role") != "admin":
                    task_path = _imagegen_task_dir(state.config) / f"{task_id.strip()}.json"
                    is_owner = False
                    if task_path.is_file():
                        try:
                            rec = json.loads(task_path.read_text(encoding="utf-8"))
                            is_owner = (
                                (user.get("id") is not None and rec.get("account_user_id") == user.get("id"))
                                or (str(user.get("username") or "").strip() and rec.get("account_username") == user.get("username"))
                            )
                        except (OSError, ValueError):
                            is_owner = False
                    if not is_owner:
                        self._send_json({"ok": False, "error": "IMAGEGEN_TASK_DELETE_ADMIN_ONLY"}, HTTPStatus.FORBIDDEN)
                        return
            if self._reject_forbidden_imagegen_task_id(task_id):
                return
            try:
                result = _delete_imagegen_task_record(state, task_id)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    **result,
                    "tasks": self._visible_imagegen_tasks(),
                    "imagegen_quota": self._account_imagegen_quota(user),
                }
            )

        def _import_imagegen_batch(self, payload: dict) -> None:
            package_path = self._package_path_from_payload(payload)
            if package_path is None:
                return
            if self._reject_forbidden_imagegen_package(package_path):
                return
            try:
                summary = state.service.import_imagegen_batch_outputs(state.config, package_path)
                _mark_imagegen_task_import_requested(state, package_path)
                status = _persist_imagegen_task_status(state, package_path, _status_for_imagegen_task(state, package_path, _engine_for_imagegen_package(state, package_path)))
                review = self._visible_review_payload(_load_review_payload(state.config))
            except FileNotFoundError:
                self._send_json(
                    {
                        "ok": False,
                        "error": "这条任务的出图记录已过期或被服务器清理，不能加入审核。",
                        "code": "IMAGEGEN_TASK_EXPIRED",
                    },
                    HTTPStatus.GONE,
                )
                return
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "summary": self._visible_imagegen_summary(summary),
                    "status": self._visible_imagegen_status(status),
                    "review": review,
                    "tasks": self._visible_imagegen_tasks(),
                }
            )

        def _open_output_directory(self, payload: dict) -> None:
            raw_path = str(payload.get("path", "")).strip()
            if not raw_path:
                self._send_json({"ok": False, "error": "path is required"}, HTTPStatus.BAD_REQUEST)
                return
            package_path_text = str(payload.get("packagePath", "")).strip()
            if self._package_path_from_payload(payload) is None:
                return
            if package_path_text and self._reject_forbidden_imagegen_package(Path(package_path_text).expanduser()):
                return
            target = Path(raw_path).expanduser()
            try:
                target.mkdir(parents=True, exist_ok=True)
                subprocess.run(["open", str(target)], check=True)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "path": str(target)})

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
                    "report": _delivery_report_payload(report, package_root),
                }
            )

        def _validate_delivery(self, payload: dict) -> None:
            package_root = Path(str(payload.get("packageRoot", ""))).expanduser()
            report = state.service.validate_delivery_package(package_root)
            self._send_json(
                {
                    "ok": True,
                    "report": _delivery_report_payload(report, package_root),
                }
            )

        def _audit_outputs(self, payload: dict) -> None:
            if self._reject_non_admin_for_account_mode():
                return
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
                include_missing_outputs=False,
            )
            state.service.write_review_manifest(state.config, report)
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _update_review_status(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            status = str(payload.get("status", ""))
            note = str(payload.get("note", ""))
            if not job_id:
                self._send_json({"ok": False, "error": "jobId is required"}, HTTPStatus.BAD_REQUEST)
                return
            if self._reject_forbidden_review_job_id(job_id):
                return
            try:
                state.service.update_review_manifest_status(state.config, job_id=job_id, manual_status=status, note=note)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _update_review_status_bulk(self, payload: dict) -> None:
            raw_ids = payload.get("jobIds", [])
            if not isinstance(raw_ids, list):
                self._send_json({"ok": False, "error": "jobIds must be a list"}, HTTPStatus.BAD_REQUEST)
                return
            job_ids = list(dict.fromkeys(str(item).strip() for item in raw_ids if str(item).strip()))
            status = str(payload.get("status", ""))
            note = str(payload.get("note", ""))
            if not job_ids:
                self._send_json({"ok": False, "error": "jobIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            for job_id in job_ids:
                if self._reject_forbidden_review_job_id(job_id):
                    return
            try:
                for job_id in job_ids:
                    state.service.update_review_manifest_status(
                        state.config,
                        job_id=job_id,
                        manual_status=status,
                        note=note,
                    )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _update_review_quality(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            quality_issue = str(payload.get("qualityIssue", ""))
            note = str(payload.get("note", ""))
            if not job_id or not quality_issue:
                self._send_json({"ok": False, "error": "jobId and qualityIssue are required"}, HTTPStatus.BAD_REQUEST)
                return
            if self._reject_forbidden_review_job_id(job_id):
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
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _update_review_quality_bulk(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            quality_issues = [str(issue) for issue in payload.get("qualityIssues", []) if str(issue).strip()]
            note = str(payload.get("note", ""))
            if not job_id:
                self._send_json({"ok": False, "error": "jobId is required"}, HTTPStatus.BAD_REQUEST)
                return
            if self._reject_forbidden_review_job_id(job_id):
                return
            try:
                state.service.update_review_manifest_quality_issues(
                    state.config,
                    job_id=job_id,
                    quality_issues=quality_issues,
                    note=note,
                )
                if quality_issues:
                    state.service.update_review_manifest_status(
                        state.config,
                        job_id=job_id,
                        manual_status="regenerate",
                        note=note or "人工标记问题需重出",
                    )
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _delete_review_item(self, payload: dict) -> None:
            job_id = str(payload.get("jobId", ""))
            if not job_id:
                self._send_json({"ok": False, "error": "jobId is required"}, HTTPStatus.BAD_REQUEST)
                return
            if self._reject_forbidden_review_job_id(job_id):
                return
            try:
                self._remove_review_manifest_item(job_id)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _delete_review_files(self, payload: dict) -> None:
            raw_job_ids = payload.get("jobIds", [])
            if not isinstance(raw_job_ids, list):
                self._send_json({"ok": False, "error": "jobIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            job_ids = [str(job_id).strip() for job_id in raw_job_ids if str(job_id).strip()]
            if not job_ids:
                self._send_json({"ok": False, "error": "jobIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            deleted_count = 0
            trashed_count = 0
            deleted_without_download_items: list[dict] = []
            deleted_after_download_items: list[dict] = []
            downloaded_job_ids = _downloaded_review_job_ids(state)
            current_user = self._current_user()
            deleted_by_user_id = _review_asset_event_user_id(current_user)
            deleted_by_username = str(current_user.get("username", "")) if current_user is not None else ""
            try:
                for job_id in job_ids:
                    if self._reject_forbidden_review_job_id(job_id):
                        return
                    item = self._review_item_for_job_id(job_id)
                    if item is None:
                        raise KeyError(f"review item not found: {job_id}")
                    output_path = Path(str(item.get("output_path", ""))).expanduser()
                    if output_path.exists() and output_path.is_file():
                        record = _review_item_task_record(state, item)
                        owner_id = _imagegen_task_billing_user_id(record) if record is not None else deleted_by_user_id
                        owner_name = (
                            _platform_username_for_user_id(state, owner_id)
                            or str((record or {}).get("account_username", ""))
                            or deleted_by_username
                        )
                        downloaded = job_id in downloaded_job_ids
                        trashed = move_review_item_to_trash(
                            state.config.log_root,
                            item,
                            deleted_by_user_id=deleted_by_user_id,
                            deleted_by_username=deleted_by_username,
                            operator_user_id=owner_id,
                            operator_username=owner_name,
                            downloaded_before_delete=downloaded,
                        )
                        if trashed is not None:
                            trashed_count += 1
                        deleted_count += 1
                        if not downloaded:
                            deleted_without_download_items.append(item)
                        else:
                            deleted_after_download_items.append(item)
                    self._remove_review_manifest_item(job_id)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            deleted_without_download_count = _append_review_asset_events(
                state,
                "deleted_without_download",
                deleted_without_download_items,
                current_user,
            )
            deleted_after_download_count = _append_review_asset_events(
                state,
                "deleted_after_download",
                deleted_after_download_items,
                current_user,
            )
            trash_payload = self._review_trash_response_payload(purge=False)
            self._send_json(
                {
                    "ok": True,
                    "deleted_count": deleted_count,
                    "trashed_count": trashed_count,
                    "retention_hours": REVIEW_TRASH_RETENTION_HOURS,
                    "trash_count": trash_payload["count"],
                    "deleted_without_download_count": deleted_without_download_count,
                    "deleted_after_download_count": deleted_after_download_count,
                    "review": self._review_response_payload(),
                }
            )

        def _restore_review_trash_files(self, payload: dict) -> None:
            raw_trash_ids = payload.get("trashIds", [])
            if not isinstance(raw_trash_ids, list):
                self._send_json({"ok": False, "error": "trashIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            trash_ids = [str(value).strip() for value in raw_trash_ids if str(value).strip()]
            if not trash_ids:
                self._send_json({"ok": False, "error": "trashIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            purge_expired_review_trash(state.config.log_root)
            for trash_id in trash_ids:
                entry = get_review_trash_entry(state.config.log_root, trash_id)
                if entry is not None and not self._current_user_can_access_review_trash_entry(entry):
                    self._send_json({"ok": False, "error": "REVIEW_TRASH_FORBIDDEN"}, HTTPStatus.FORBIDDEN)
                    return
            restored_items: list[dict] = []
            missing_count = 0
            try:
                for trash_id in trash_ids:
                    restored = restore_review_trash_entry(state.config.log_root, trash_id)
                    if restored is None:
                        missing_count += 1
                        continue
                    item = restored.get("item")
                    if isinstance(item, dict):
                        restored_items.append(item)
                if restored_items:
                    self._restore_review_manifest_items(restored_items)
                    _append_review_asset_events(state, "restored", restored_items, self._current_user())
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            trash_payload = self._review_trash_response_payload(purge=False)
            self._send_json(
                {
                    "ok": True,
                    "restored_count": len(restored_items),
                    "missing_count": missing_count,
                    "trash_count": trash_payload["count"],
                    "trash": trash_payload,
                    "review": self._review_response_payload(),
                }
            )

        def _record_review_download(self, payload: dict) -> None:
            raw_job_ids = payload.get("jobIds", [])
            if not isinstance(raw_job_ids, list):
                self._send_json({"ok": False, "error": "jobIds is required"}, HTTPStatus.BAD_REQUEST)
                return
            items: list[dict] = []
            try:
                for job_id in [str(value).strip() for value in raw_job_ids if str(value).strip()]:
                    if self._reject_forbidden_review_job_id(job_id):
                        return
                    item = self._review_item_for_job_id(job_id)
                    if item is None:
                        raise KeyError(f"review item not found: {job_id}")
                    items.append(item)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            recorded_count = _append_review_asset_events(state, "download", items, self._current_user())
            self._send_json({"ok": True, "recorded_count": recorded_count})

        def _delete_all_review_items(self) -> None:
            try:
                self._delete_visible_review_items()
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "review": self._review_response_payload()})

        def _export_review_csv(self) -> None:
            try:
                csv_path = self._export_visible_review_csv()
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    "csv_path": str(csv_path),
                    "csv_url": _media_url(csv_path),
                    "review": self._review_response_payload(),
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

        def _export_review_regeneration_imagegen(self, payload: dict) -> None:
            current_user = self._current_user()
            if self._reject_if_imagegen_quota_reached(current_user):
                return
            engine = "ark"
            provider = self._generation_provider(payload)
            provider_connection = self._generation_connection(provider)
            ark_size = str(payload.get("arkSize", "")).strip() or "2048x2048"
            aspect_ratio = str(payload.get("aspectRatio", "")).strip() or ""
            prompt_version = normalize_prompt_version(payload.get("promptVersion") or "v6.0")
            output_root_text = str(payload.get("outputRoot", "")).strip()
            output_root = Path(output_root_text).expanduser() if output_root_text else None
            if self._reject_forbidden_output_root(output_root):
                return
            selected_job_ids = {
                str(job_id).strip()
                for job_id in payload.get("jobIds", [])
                if str(job_id).strip()
            }
            package_path = None
            try:
                task_id = _new_imagegen_task_id(f"review-{engine}")
                current_user = self._current_user()
                if self._account_mode_enabled() and current_user is not None:
                    output_root = _account_output_root(state.config, current_user, task_id)
                final_package_path = _imagegen_task_dir(state.config) / f"{task_id}.jsonl"
                package_path = final_package_path.with_suffix(".pending")
                review_payload = self._review_response_payload() if self._account_mode_enabled() else _load_review_payload(state.config)
                if selected_job_ids:
                    review_payload = dict(review_payload)
                    review_payload["items"] = [
                        item
                        for item in review_payload.get("items", [])
                        if isinstance(item, dict) and str(item.get("job_id", "")) in selected_job_ids
                    ]
                    if not review_payload["items"]:
                        raise ValueError("未找到可重出的已选图片")
                    review_payload["summary"] = PipelineService._review_summary(review_payload["items"])
                package_path = state.service.export_review_regeneration_imagegen_package(
                    state.config,
                    output_path=package_path,
                    output_root=output_root,
                    include_auto_failed=bool(payload.get("includeAutoFailed")),
                    output_size=ark_size,
                    aspect_ratio=aspect_ratio,
                    review_payload=review_payload,
                    prompt_version=prompt_version,
                )
                batch_limit = _max_images_per_batch()
                rows = _read_jsonl(package_path)
                if len(rows) > batch_limit:
                    package_path.unlink(missing_ok=True)
                    self._send_json(
                        {
                            "ok": False,
                            "error": f"单次生成任务最多支持 {batch_limit} 张图片，当前共 {len(rows)} 张，请分批提交",
                            "code": "BATCH_LIMIT_EXCEEDED",
                        },
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                provider_model = self._generation_model(payload, provider)
                with state.generation_submit_lock:
                    if self._reject_if_imagegen_quota_reached(current_user, cleanup_path=package_path):
                        return
                    duplicate = _recent_duplicate_generation(
                        state,
                        package_path,
                        int(current_user["id"]) if current_user is not None else None,
                        provider=provider,
                        generation_model=provider_model,
                    )
                    if duplicate is not None:
                        package_path.unlink(missing_ok=True)
                        self._send_json(
                            {
                                "ok": False,
                                "error": "相同商品、模特、场景和视角在 15 分钟内已经提交。请先查看原任务，系统不会重复请求生成。",
                                "code": "DUPLICATE_GENERATION_PROTECTED",
                                "original_task_id": duplicate["task_id"],
                                "remaining_seconds": duplicate["remaining_seconds"],
                            },
                            HTTPStatus.CONFLICT,
                        )
                        return
                    package_path.replace(final_package_path)
                    package_path = final_package_path
                    status = _status_for_imagegen_task(state, package_path, engine)
                    reservation = self._reserve_generation_balance(payload, package_path=package_path, require_ark_key=True)
                    if reservation is not None and reservation.get("response_sent"):
                        return
                    task = _write_imagegen_task_record(
                        state,
                        task_id=task_id,
                        engine=engine,
                        generation_model=provider_model,
                        provider_endpoint_id=provider_model,
                        provider=provider,
                        provider_base_url=provider_connection["base_url"],
                        package_path=package_path,
                        selected_products=sorted({str(row.get("product_name", "")) for row in rows if row.get("product_name")}),
                        model="审核重出",
                        scenes=sorted({str(row.get("scene_id", "")) for row in rows if row.get("scene_id")}),
                        output_root=output_root,
                        status=status,
                        billing_metadata=reservation,
                        prompt_version=prompt_version,
                    )
                    run_state = _start_ark_imagegen_background(state, package_path, model=task["generation_model"], provider=provider, api_key=provider_connection["api_key"], endpoint=provider_connection["endpoint"], size=ark_size)
            except Exception as exc:  # noqa: BLE001
                if package_path is not None and package_path.suffix == ".pending":
                    package_path.unlink(missing_ok=True)
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(
                {
                    "ok": True,
                    **run_state,
                    "task": self._visible_imagegen_task_record(task),
                    "tasks": self._visible_imagegen_tasks(),
                    **self._package_response_fields(package_path),
                    "status": status,
                    "review": self._review_response_payload(),
                    **({"plan_id": reservation["plan_id"], "billing": reservation["billing"]} if reservation else {}),
                }
            )

        def _selling_points_user_and_admin(self) -> tuple[dict | None, bool]:
            user = self._current_user() if self._account_mode_enabled() else None
            is_admin = bool((user or {}).get("role") == "admin") if self._account_mode_enabled() else True
            return user, is_admin

        def _selling_points_ark_credentials(self) -> tuple[str, str]:
            user = self._current_user() if self._account_mode_enabled() else None
            if self._account_mode_enabled() and user is not None:
                api_key = _account_ark_api_key(state, user)
                endpoint_id = _account_ark_endpoint_id(state, user)
                prefs = _effective_account_web_ui_preferences(state.config, user)
                preferred_model = _resolve_generation_model("ark", prefs.get("ark_model") or SP_DEFAULT_ARK_IMAGE_MODEL, endpoint_id)
                return api_key, preferred_model or SP_DEFAULT_ARK_IMAGE_MODEL
            api_key = _current_ark_api_key(state)
            return api_key, SP_DEFAULT_ARK_IMAGE_MODEL

        def _decorate_selling_point_task(self, rec: Mapping[str, object]) -> dict:
            item = dict(rec)
            task_id = str(item.get("task_id") or "")
            source_file = str(item.get("source_file") or "source.jpg")
            item["source_url"] = f"/api/selling-points/image?taskId={quote(task_id)}&file={quote(source_file)}"
            item["zip_url"] = f"/api/selling-points/download?taskId={quote(task_id)}"
            decorated_outputs = []
            for out in item.get("outputs") or []:
                if not isinstance(out, Mapping):
                    continue
                row = dict(out)
                fname = str(row.get("file") or "")
                row["url"] = f"/api/selling-points/image?taskId={quote(task_id)}&file={quote(fname)}"
                row["download_url"] = f"/api/selling-points/image?taskId={quote(task_id)}&file={quote(fname)}&download=1"
                decorated_outputs.append(row)
            item["outputs"] = decorated_outputs
            return item

        def _selling_points_config(self) -> None:
            user, is_admin = self._selling_points_user_and_admin()
            ds = resolve_deepseek_config()
            ark_key, ark_model = self._selling_points_ark_credentials()
            history = [
                self._decorate_selling_point_task(row)
                for row in list_selling_point_tasks(state.config.output_root, user=user, is_admin=is_admin, limit=24)
            ]
            self._send_json(
                {
                    "ok": True,
                    "default_llm": "deepseek",
                    "deepseek_configured": bool(ds.get("configured")),
                    "deepseek_model": str(ds.get("model") or "deepseek-chat"),
                    "default_render_mode": "ark",
                    "ark_configured": bool(ark_key),
                    "default_ark_model": ark_model,
                    "languages": list(SELLING_POINT_LANGUAGES.values()),
                    "aspect_ratios": [
                        {"ratio": k, "label": v["label"], "hint": v["hint"], "ark_size": v["ark_size"]}
                        for k, v in SELLING_POINT_ASPECT_RATIOS.items()
                    ],
                    "style_presets": [
                        {
                            "id": p["id"],
                            "name": p["name"],
                            "subtitle": p["subtitle"],
                            "description": p["description"],
                            "swatches": p["swatches"],
                            "layout_side": str(p.get("layout_side") or "right"),
                            "supports_badges": bool(p.get("supports_badges")),
                            "default_badge_size": str(p.get("default_badge_size") or ""),
                            "default_badge_highlight": str(p.get("default_badge_highlight") or ""),
                            "sample_cn": str(p.get("sample_cn") or ""),
                            "sample_translations": p.get("sample_translations") or {},
                        }
                        for p in SELLING_POINT_STYLE_PRESETS
                    ],
                    "history": history,
                }
            )

        def _selling_points_history(self) -> None:
            user, is_admin = self._selling_points_user_and_admin()
            history = [
                self._decorate_selling_point_task(row)
                for row in list_selling_point_tasks(state.config.output_root, user=user, is_admin=is_admin, limit=30)
            ]
            self._send_json({"ok": True, "history": history})

        def _selling_points_translate(self, payload: dict) -> None:
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "提交内容无效"}, HTTPStatus.BAD_REQUEST)
                return
            source = parse_chinese_selling_points(
                raw_text=str(payload.get("rawText") or ""),
                title=str(payload.get("title") or ""),
                subtitle=str(payload.get("subtitle") or ""),
                bullets=payload.get("bullets") if isinstance(payload.get("bullets"), list) else None,
            )
            langs = normalize_sp_languages(payload.get("languages") or ["ru", "en", "es"])
            llm_provider = str(payload.get("llmProvider") or "deepseek").strip().lower()
            ark_key, _ = self._selling_points_ark_credentials()
            try:
                result = translate_selling_points(
                    source=source,
                    target_languages=langs,
                    llm_provider=llm_provider,
                    ark_api_key=ark_key,
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            except RuntimeError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_GATEWAY)
                return
            self._send_json({"ok": True, "source": source, **result})

        def _selling_points_generate(self, payload: dict) -> None:
            if not isinstance(payload, dict):
                self._send_json({"ok": False, "error": "提交内容无效"}, HTTPStatus.BAD_REQUEST)
                return
            user, _ = self._selling_points_user_and_admin()
            ark_key, default_ark_model = self._selling_points_ark_credentials()
            requested_model = str(payload.get("arkModel") or "").strip()
            if requested_model in {"", "default", "account"}:
                effective_model = default_ark_model
            else:
                effective_model = requested_model
            source = parse_chinese_selling_points(
                raw_text=str(payload.get("rawText") or ""),
                title=str(payload.get("title") or ""),
                subtitle=str(payload.get("subtitle") or ""),
                bullets=payload.get("bullets") if isinstance(payload.get("bullets"), list) else None,
            )
            translations = payload.get("translations") if isinstance(payload.get("translations"), dict) else {}
            badge_size = str(payload.get("badgeSize") or "").strip()
            badge_highlight = str(payload.get("badgeHighlight") or "").strip()
            if badge_size or badge_highlight:
                enriched_translations: dict[str, dict] = {}
                for k, v in translations.items():
                    entry = dict(v) if isinstance(v, dict) else {}
                    if badge_size and not entry.get("badge_size"):
                        entry["badge_size"] = badge_size
                    if badge_highlight and not entry.get("badge_highlight"):
                        entry["badge_highlight"] = badge_highlight
                    enriched_translations[k] = entry
                translations = enriched_translations
            langs = normalize_sp_languages(payload.get("languages") or ["ru"])
            ratio = normalize_sp_aspect_ratio(payload.get("aspectRatio") or "3:4")
            style_id = normalize_sp_style_id(payload.get("styleId") or "ozon_right_clean")
            render_mode = normalize_sp_render_mode(payload.get("renderMode") or "ark")
            auto_expand = payload.get("autoExpand", True) is not False
            source_image_data = str(payload.get("sourceImageData") or "").strip()
            source_filename = str(payload.get("sourceFilename") or "source.jpg").strip()
            if not source_image_data:
                self._send_json({"ok": False, "error": "请先上传原素材图片"}, HTTPStatus.BAD_REQUEST)
                return
            with state.generation_submit_lock:
                if self._reject_if_imagegen_quota_reached(user):
                    return
            try:
                record = generate_selling_point_task(
                    output_root=state.config.output_root,
                    user=user,
                    source_image_data=source_image_data,
                    source_filename=source_filename,
                    chinese_source=source,
                    translations=translations,
                    languages=langs,
                    aspect_ratio=ratio,
                    style_id=style_id,
                    render_mode=render_mode,
                    auto_expand=auto_expand,
                    ark_api_key=ark_key,
                    ark_model=effective_model,
                    billing_log_root=state.config.log_root,
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            except RuntimeError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_GATEWAY)
                return
            self._send_json({"ok": True, "task": self._decorate_selling_point_task(record)})

        def _selling_points_image(self, query: dict[str, list[str]]) -> None:
            user, is_admin = self._selling_points_user_and_admin()
            task_id = str(query.get("taskId", [""])[0]).strip()
            filename = str(query.get("file", [""])[0]).strip()
            path = resolve_selling_point_file(
                state.config.output_root,
                task_id=task_id,
                filename=filename,
                user=user,
                is_admin=is_admin,
            )
            if path is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            as_download = str(query.get("download", [""])[0]).strip() == "1"
            data = path.read_bytes()
            ctype = mimetypes.guess_type(path.name)[0] or "image/jpeg"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
            if as_download:
                self.send_header("Content-Disposition", f'attachment; filename="{quote(path.name)}"')
            self.end_headers()
            self.wfile.write(data)

        def _selling_points_download(self, query: dict[str, list[str]]) -> None:
            user, is_admin = self._selling_points_user_and_admin()
            task_id = str(query.get("taskId", [""])[0]).strip()
            packed = build_selling_point_zip_bytes(
                state.config.output_root,
                task_id=task_id,
                user=user,
                is_admin=is_admin,
            )
            if packed is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            zip_name, data = packed
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{quote(zip_name)}"')
            self.end_headers()
            self.wfile.write(data)

        def _selling_points_delete(self, payload: dict) -> None:
            user, is_admin = self._selling_points_user_and_admin()
            task_id = str((payload or {}).get("taskId") or "").strip()
            if not task_id:
                self._send_json({"ok": False, "error": "缺少 taskId"}, HTTPStatus.BAD_REQUEST)
                return
            deleted = delete_selling_point_task(
                state.config.output_root,
                task_id=task_id,
                user=user,
                is_admin=is_admin,
            )
            if not deleted:
                self._send_json({"ok": False, "error": "任务不存在或无权删除"}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "deleted": task_id})

        def _read_json(self, *, max_bytes: int = 5 * 1024 * 1024) -> dict:
            try:
                length = int(self.headers.get("content-length", "0"))
            except ValueError as exc:
                raise ValueError("invalid_content_length") from exc
            if length < 0:
                raise ValueError("invalid_content_length")
            if length > max_bytes:
                raise ValueError("payload_too_large")
            if length == 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _read_form_data(self) -> tuple[dict[str, str], dict[str, Path]]:
            upload_root = state.config.log_root / "web_uploads"
            try:
                length = int(self.headers.get("content-length", "0"))
            except ValueError as exc:
                raise ValueError("invalid_content_length") from exc
            if length < 0:
                raise ValueError("invalid_content_length")
            if length > 64 * 1024 * 1024:
                raise ValueError("payload_too_large")
            return parse_form_data(self.headers, self.rfile.read(length), upload_root)

        def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK, headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.name in {"index.html", "app.js"}:
                text = _normalize_static_content(path.name, path.read_text(encoding="utf-8"))
                body = text.encode("utf-8")
                if "charset" not in content_type:
                    content_type = f"{content_type}; charset=utf-8"
            else:
                body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(len(body)))
            if path.name in {"index.html", "app.js", "styles.css", "review-layout.css", "review-layout.js", "design-system-ai.css"}:
                self.send_header("cache-control", "no-store, max-age=0")
            self.end_headers()
            self.wfile.write(body)

    return WebHandler
