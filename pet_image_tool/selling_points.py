from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import threading
from typing import Any, Mapping
from urllib import error as urlerror, request as urlrequest
import uuid
import zipfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .ark_image import ArkImageConfig, ArkImageRequestError, generate_ark_image
from .selling_points_html import render_selling_point_html, size_badge_label


DEFAULT_DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_ARK_CHAT_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
DEFAULT_ARK_CHAT_MODEL = "doubao-seed-2-0-lite-260428"
DEFAULT_ARK_IMAGE_ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
DEFAULT_ARK_IMAGE_MODEL = "doubao-seedream-5-5-261028"
MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
SELLING_POINTS_BILLING_FILENAME = "selling_points_billing.jsonl"
_BILLING_LOG_LOCK = threading.Lock()


def append_selling_point_billing_event(log_root: Path | None, event: Mapping[str, Any]) -> None:
    """Append a single selling-point billing event as a JSON line."""
    if log_root is None:
        return
    path = Path(log_root) / SELLING_POINTS_BILLING_FILENAME
    line = json.dumps(dict(event), ensure_ascii=False) + "\n"
    with _BILLING_LOG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)


def read_selling_point_billing_events(log_root: Path | None) -> list[dict[str, Any]]:
    """Read persisted selling-point billing events from JSONL."""
    if log_root is None:
        return []
    path = Path(log_root) / SELLING_POINTS_BILLING_FILENAME
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with _BILLING_LOG_LOCK:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            rows.append(parsed)
    return rows


def _parse_size_dims(size_text: str) -> tuple[int | None, int | None]:
    text = str(size_text or "").strip().lower()
    if "x" in text:
        parts = text.split("x", 1)
        try:
            w, h = int(parts[0].strip()), int(parts[1].strip())
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    return None, None

SELLING_POINT_LANGUAGES: dict[str, dict[str, str]] = {
    "ru": {"code": "ru", "label": "俄语 (RU)", "native": "Русский", "badge": "Ozon 主力"},
    "en": {"code": "en", "label": "英语 (EN)", "native": "English", "badge": "欧美通用"},
    "es": {"code": "es", "label": "西语 (ES)", "native": "Español", "badge": "西语市场"},
}

SELLING_POINT_ASPECT_RATIOS: dict[str, dict[str, Any]] = {
    "3:4": {
        "ratio": "3:4",
        "label": "3:4 竖图",
        "hint": "Ozon 服装主力",
        "ark_size": "1392x1856",
        "outpaint_size": "1392x1856",
        "precise_size": (1200, 1600),
    },
    "1:1": {
        "ratio": "1:1",
        "label": "1:1 方图",
        "hint": "通用主图",
        "ark_size": "1600x1600",
        "outpaint_size": "1600x1600",
        "precise_size": (1600, 1600),
    },
    "4:3": {
        "ratio": "4:3",
        "label": "4:3 横图",
        "hint": "横版展示",
        "ark_size": "1856x1392",
        "outpaint_size": "1856x1392",
        "precise_size": (1600, 1200),
    },
}

SELLING_POINT_STYLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "ozon_right_clean",
        "name": "右侧极简圆标",
        "subtitle": "连体衣/居家服 · 呼吸感强",
        "description": "顶部深色标题 + 右侧竖排纯白圆底线性图标与短句，底部完全留白不压宠物，Ozon 居家服/连体衣高转化版式。",
        "swatches": ["#FFFFFF", "#3B2840", "#6B4E71"],
        "layout_side": "right",
        "supports_badges": False,
        "default_badge_size": "",
        "default_badge_highlight": "",
        "sample_cn": "狗狗保暖连体衣\n轻松出门不繁琐\n轻盈保暖\n带牵引D环\n腰部可调节",
        "sample_translations": {
            "ru": {
                "title": "Тёплый комбинезон для собак",
                "subtitle": "Удобная прогулка без лишних сборов",
                "bullets": ["Лёгкий и тёплый", "С кольцом для поводка", "Регулируемый пояс"],
            },
            "en": {
                "title": "Warm Dog Bodysuit",
                "subtitle": "Easy walks without extra gear",
                "bullets": ["Light & warm", "Built-in leash D-ring", "Adjustable waist"],
            },
            "es": {
                "title": "Mono cálido para perros",
                "subtitle": "Paseos cómodos sin complicaciones",
                "bullets": ["Ligero y cálido", "Anilla para correa", "Cintura ajustable"],
            },
        },
        "ai_direction": (
            "Top-performing Russian Ozon pet apparel cover aesthetic (harmonized with the garment's exact color palette): "
            "At the top center over a clean sunlit background, a single-line bold modern geometric sans-serif main headline "
            "in a deep rich hue matching the garment (e.g. deep plum-purple for purple clothes, deep espresso for warm clothes) "
            "with a crisp subtitle directly beneath. "
            "Along the right side wrapping gracefully around the pet, 3 vertically stacked pure white soft-shadow circular badges "
            "containing refined hand-drawn minimalist line icons in the garment's deep accent color, each paired with large, "
            "high-contrast, crisp bold text directly underneath and a delicate thin horizontal hairline separator between items. "
            "Zero boxes behind the text, zero white borders, editorial cozy lighting, bottom left completely clean."
        ),
    },
    {
        "id": "ozon_cream_cute",
        "name": "萌宠圆徽章+尺码",
        "subtitle": "卫衣/可爱款 · 奶油亲和",
        "description": "顶部白描边暖棕大字 + 左侧纯白圆徽章 + 右侧虚线尺码角标，适合泰迪/比熊萌系卫衣与家居服。",
        "swatches": ["#FFF8F0", "#5C3D2E", "#E6B89C"],
        "layout_side": "left",
        "supports_badges": True,
        "default_badge_size": "XS-XL",
        "default_badge_highlight": "",
        "sample_cn": "萌宠加绒卫衣\n软糯保暖超舒适\n狗狗猫咪通用\n亲肤优质面料\n每天舒适陪伴",
        "sample_translations": {
            "ru": {
                "title": "ТОЛСТОВКА",
                "subtitle": "ДЛЯ ПИТОМЦА · МЯГКО И ТЕПЛО",
                "bullets": ["Для собак и кошек", "Премиум материал", "Комфорт каждый день"],
            },
            "en": {
                "title": "PET HOODIE",
                "subtitle": "SOFT, WARM & COZY",
                "bullets": ["For dogs & cats", "Premium soft fleece", "All-day comfort"],
            },
            "es": {
                "title": "SUDADERA PET",
                "subtitle": "SUAVE, CÁLIDA Y CÓMODA",
                "bullets": ["Para perros y gatos", "Tejido premium suave", "Confort diario"],
            },
        },
        "ai_direction": (
            "Cute cozy Ozon pet sweatshirt cover aesthetic (harmonized with the garment's palette): "
            "At the top center, a huge chunky rounded display headline with a thick crisp white sticker outline and soft shadow, "
            "above a pastel-tinted pill subtitle flanked by tiny charming hand-drawn hearts. "
            "Wrapping along the left side around the pet, 3 large glowing white circular badges featuring cute two-tone minimalist "
            "illustrations (paw, cotton cloud, clasp/heart) and bold readable labels inside each circle. "
            "On the upper-right margin, a soft pastel rounded tag with a dashed stitched inner border and tiny paw icon displaying the size range."
        ),
    },
    {
        "id": "ozon_winter_badge",
        "name": "冬季醒目红标",
        "subtitle": "棉服/冬装 · 温度+尺码",
        "description": "顶部红底白字主标 + 左侧红圆标白胶囊 + 右侧温度/尺码高亮卡，适合秋冬棉服、羽绒马甲冲刺点击率。",
        "swatches": ["#C81E2B", "#FFFFFF", "#1F2937"],
        "layout_side": "left",
        "supports_badges": True,
        "default_badge_size": "XS-XL",
        "default_badge_highlight": "До -20°",
        "sample_cn": "冬季保暖马甲\n防风加厚款\n贴合不束缚\n夜间反光条\n公母犬通用",
        "sample_translations": {
            "ru": {
                "title": "Попона зимняя",
                "subtitle": "Надёжная защита в мороз",
                "bullets": ["Универсальная посадка", "Светоотражающие элементы", "Для девочек и мальчиков"],
            },
            "en": {
                "title": "Winter Dog Vest",
                "subtitle": "Warm protection in freezing cold",
                "bullets": ["Universal fit", "Reflective safety trim", "For boys & girls"],
            },
            "es": {
                "title": "Chaleco invierno",
                "subtitle": "Protección térmica en frío",
                "bullets": ["Ajuste universal", "Bandas reflectantes", "Para macho y hembra"],
            },
        },
        "ai_direction": (
            "High-CTR winter Ozon pet vest cover aesthetic: "
            "At the top center, a dynamic slightly-tilted (-3 deg) bold crimson-red rounded banner with thick italic white display text "
            "and delicate snowflakes, tucked right above a slightly-tilted crisp white pill with bold dark italic subtitle. "
            "On the left side wrapping around the pet, 3 vibrant red circular icon badges overlapping clean white rounded pills with bold text. "
            "On the right side, a bold two-tier red temperature/highlight badge (large bold number + snowflake & thermometer icon) "
            "above a clean white rounded size card with bold red italic letters."
        ),
    },
    {
        "id": "ozon_outdoor_pro",
        "name": "户外功能左栏卡",
        "subtitle": "防水/功能款 · 强对比",
        "description": "顶部深蓝大字 + 橙色副标 + 左侧功能图标方卡与尺码条，适合冲锋衣、防水马甲等功能型爆款。",
        "swatches": ["#1B3252", "#EA580C", "#F8FAFC"],
        "layout_side": "left",
        "supports_badges": True,
        "default_badge_size": "S·M·L·XL·2XL",
        "default_badge_highlight": "НЕ ПРОМОКАЕТ",
        "sample_cn": "户外防风马甲\n全犬种适用\n防泼水面料\n加绒锁温保暖\n舒适贴合不磨毛",
        "sample_translations": {
            "ru": {
                "title": "ЖИЛЕТ ДЛЯ СОБАК",
                "subtitle": "РАЗНЫХ ПОРОД",
                "bullets": ["Защита от влаги", "Сохраняет тепло", "Удобная посадка"],
            },
            "en": {
                "title": "DOG VEST",
                "subtitle": "ALL BREEDS & SIZES",
                "bullets": ["Water-repellent shell", "Thermal fleece lining", "Chafe-free comfort fit"],
            },
            "es": {
                "title": "CHALECO PERRO",
                "subtitle": "TODAS LAS RAZAS",
                "bullets": ["Repelente al agua", "Forro polar térmico", "Ajuste sin rozaduras"],
            },
        },
        "ai_direction": (
            "High-impact outdoor pet gear Ozon cover aesthetic: "
            "At the top center, an extra-tall condensed bold deep-navy uppercase headline spanning the top width, "
            "above a vibrant burnt-orange gradient pill subtitle. "
            "On the left side wrapping around the pet, a glossy orange size strip above 3 frameless high-contrast feature rows "
            "(each with a glossy burnt-orange rounded-square icon badge on the left and bold dark-navy condensed text on the right, "
            "separated by thin dark hairlines), plus a compact orange highlight badge at the bottom-left corner."
        ),
    },
    {
        "id": "editorial",
        "name": "大气端庄",
        "subtitle": "品牌画报 · 暖米金调",
        "description": "居中品牌感主标题 + 底部三栏结构化卖点条，稳重耐看，适合高客单主推款。",
        "swatches": ["#F5EEE4", "#2A1C13", "#B08656"],
        "layout_side": "bottom",
        "supports_badges": False,
        "default_badge_size": "",
        "default_badge_highlight": "",
        "sample_cn": "轻奢格纹针织衫\n秋冬优雅穿搭\n亲肤羊绒手感\n弹性罗纹收口\n猫狗皆可穿",
        "sample_translations": {
            "ru": {
                "title": "Уютный свитер",
                "subtitle": "ЭЛЕГАНТНАЯ КОЛЛЕКЦИЯ",
                "bullets": ["Мягкая пряжа", "Эластичная посадка", "Для собак и кошек"],
            },
            "en": {
                "title": "Knit Pet Sweater",
                "subtitle": "AUTUMN · WINTER EDIT",
                "bullets": ["Cashmere-soft yarn", "Ribbed stretch cuffs", "For dogs & cats"],
            },
            "es": {
                "title": "Suéter elegante",
                "subtitle": "COLECCIÓN OTOÑO",
                "bullets": ["Tejido suave", "Puños elásticos", "Para perros y gatos"],
            },
        },
        "ai_direction": (
            "Brand Editorial Lookbook aesthetic: refined warm ivory/cream soft gradient veil at the top and bottom, "
            "elegant high-contrast dark espresso serif main headline centered at top with a thin champagne-gold divider "
            "and tracked-out uppercase subtitle below it; at the bottom center, a clean warm frosted-ivory horizontal "
            "panel with a delicate champagne-gold hairline border dividing the selling points evenly into neat columns. "
            "Refined, dignified, magazine-grade luxury pet fashion look."
        ),
    },
]

STYLE_PRESETS_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in SELLING_POINT_STYLE_PRESETS}
_LEGACY_STYLE_MAP: dict[str, str] = {
    "ozon_card": "ozon_right_clean",
    "quiet_luxury": "editorial",
    "detail_focus": "ozon_outdoor_pro",
    "warm_lifestyle": "ozon_cream_cute",
}


def normalize_language_codes(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = [part.strip().lower() for part in re.split(r"[,;\s]+", raw) if part.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(part).strip().lower() for part in raw if str(part).strip()]
    else:
        items = []
    seen: list[str] = []
    for code in items:
        if code in SELLING_POINT_LANGUAGES and code not in seen:
            seen.append(code)
    return seen or ["ru"]


def normalize_aspect_ratio(raw: Any) -> str:
    value = str(raw or "3:4").strip()
    return value if value in SELLING_POINT_ASPECT_RATIOS else "3:4"


def normalize_style_id(raw: Any) -> str:
    value = str(raw or "ozon_right_clean").strip().lower()
    value = _LEGACY_STYLE_MAP.get(value, value)
    return value if value in STYLE_PRESETS_BY_ID else "ozon_right_clean"


def normalize_render_mode(raw: Any) -> str:
    value = str(raw or "ark").strip().lower()
    return value if value in {"ark", "precise", "hybrid"} else "ark"


def parse_chinese_selling_points(
    *,
    raw_text: str = "",
    title: str = "",
    subtitle: str = "",
    bullets: list[str] | None = None,
) -> dict[str, Any]:
    clean_title = str(title or "").strip()
    clean_subtitle = str(subtitle or "").strip()
    clean_bullets = [str(item).strip("•-·* \t") for item in (bullets or []) if str(item).strip("•-·* \t")]

    if not clean_title and not clean_subtitle and not clean_bullets and str(raw_text or "").strip():
        lines = [line.strip("•-·* \t") for line in str(raw_text).splitlines() if line.strip("•-·* \t")]
        if lines:
            clean_title = lines[0]
        if len(lines) == 2:
            clean_subtitle = lines[1]
        elif len(lines) >= 3:
            clean_subtitle = lines[1]
            clean_bullets = lines[2:6]

    return {
        "title": clean_title,
        "subtitle": clean_subtitle,
        "bullets": clean_bullets[:5],
    }


def resolve_deepseek_config() -> dict[str, str]:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    model = os.environ.get("DEEPSEEK_MODEL", "").strip() or DEFAULT_DEEPSEEK_MODEL
    url = os.environ.get("DEEPSEEK_API_URL", "").strip() or DEFAULT_DEEPSEEK_URL

    if not api_key:
        # Optional read-only fallback to sibling pet-video-tool settings if present on the same host.
        fallback_path = Path(os.environ.get("PET_VIDEO_SETTINGS_PATH", "/opt/pet-video-tool/data/settings.json"))
        if fallback_path.is_file():
            try:
                payload = json.loads(fallback_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    candidate = str(payload.get("deepseek_api_key") or "").strip()
                    if candidate:
                        api_key = candidate
                    candidate_model = str(payload.get("deepseek_model") or "").strip()
                    if candidate_model:
                        model = candidate_model
            except Exception:  # noqa: BLE001
                pass

    return {
        "provider": "deepseek",
        "api_key": api_key,
        "model": model,
        "url": url,
        "configured": bool(api_key),
    }


def _strip_json_fences(text: str) -> str:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _call_chat_completion_json(
    *,
    url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float = 45.0,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "temperature": 0.25,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urlrequest.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=timeout_seconds) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urlerror.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"翻译接口请求失败（HTTP {exc.code}）：{detail[:240]}") from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"翻译接口连接超时或失败：{exc}") from exc

    choices = body.get("choices") or []
    content = ""
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "").strip()
    if not content:
        raise RuntimeError("翻译模型返回为空，请重试")
    try:
        parsed = json.loads(_strip_json_fences(content))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"翻译结果解析失败：{exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("翻译结果格式异常")
    return parsed


def translate_selling_points(
    *,
    source: Mapping[str, Any],
    target_languages: list[str],
    llm_provider: str = "deepseek",
    ark_api_key: str = "",
) -> dict[str, Any]:
    langs = normalize_language_codes(target_languages)
    title = str(source.get("title") or "").strip()
    subtitle = str(source.get("subtitle") or "").strip()
    bullets = [str(item).strip() for item in (source.get("bullets") or []) if str(item).strip()]
    if not title and not subtitle and not bullets:
        raise ValueError("请先输入至少一条中文卖点或主标题")

    preferred = str(llm_provider or "deepseek").strip().lower()
    ds = resolve_deepseek_config()
    if preferred == "deepseek" and ds["api_key"]:
        active_provider = "deepseek"
        api_key = ds["api_key"]
        model = ds["model"]
        url = ds["url"]
    elif ark_api_key.strip():
        active_provider = "ark"
        api_key = ark_api_key.strip()
        model = os.environ.get("ARK_CHAT_MODEL", "").strip() or DEFAULT_ARK_CHAT_MODEL
        url = os.environ.get("ARK_CHAT_URL", "").strip() or DEFAULT_ARK_CHAT_URL
    else:
        raise ValueError("DeepSeek 翻译密钥未配置，请联系管理员在服务器配置 DEEPSEEK_API_KEY")

    lang_desc = {
        "ru": "Russian (Русский) — native high-converting Ozon pet-apparel infographic style; crisp, concise, idiomatic Russian; zero literal machine translation; e.g. '羊羔绒材质 柔软亲肤' -> 'Мягкий мех «барашек» · нежный к коже', '零下也可以穿' -> 'Тепло даже в минус'.",
        "en": "English — clean, modern, high-converting US/EU pet fashion e-commerce copy; short scannable phrases.",
        "es": "Spanish (Español) — natural, idiomatic, high-converting e-commerce copy with proper Spanish accents (á, é, í, ó, ú, ñ); short scannable phrases.",
    }
    lang_instructions = "\n".join(f'- "{code}": {lang_desc[code]}' for code in langs)

    system_prompt = (
        "You are a senior cross-border e-commerce copywriter specializing in Ozon (Russia), Amazon (US/EU), "
        "and Spanish-speaking pet apparel marketplaces. "
        "Translate Chinese product selling points into concise, punchy, mobile-readable infographic copy. "
        "Rules:\n"
        "1. Keep headlines short (2-4 words) and each bullet crisp (<= 38 characters) so they look clean on 3:4 mobile cards.\n"
        "2. Preserve exact factual meaning (do not invent materials, temperatures, or specs not in the Chinese source).\n"
        "3. Return ONLY valid JSON with keys matching the requested language codes. Each language object MUST have:\n"
        '   {"title": "...", "subtitle": "...", "bullets": ["...", "..."]}\n'
        "4. If the source subtitle or bullets are empty, return empty string / empty list for that field."
    )
    user_prompt = (
        f"Target languages:\n{lang_instructions}\n\n"
        f"Chinese source selling points:\n"
        f"{json.dumps({'title': title, 'subtitle': subtitle, 'bullets': bullets}, ensure_ascii=False, indent=2)}\n\n"
        "Return strict JSON only."
    )

    raw_result = _call_chat_completion_json(
        url=url,
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
    )

    translations: dict[str, dict[str, Any]] = {}
    for code in langs:
        entry = raw_result.get(code) if isinstance(raw_result.get(code), dict) else {}
        tr_title = str(entry.get("title") or "").strip()
        tr_sub = str(entry.get("subtitle") or "").strip()
        tr_bullets_raw = entry.get("bullets")
        if isinstance(tr_bullets_raw, list):
            tr_bullets = [str(item).strip() for item in tr_bullets_raw if str(item).strip()][:5]
        else:
            tr_bullets = []
        translations[code] = {
            "title": tr_title,
            "subtitle": tr_sub,
            "bullets": tr_bullets,
        }

    return {
        "provider": active_provider,
        "model": model,
        "translations": translations,
    }


def build_ark_infographic_prompt(
    *,
    lang_code: str,
    copy_data: Mapping[str, Any],
    style_id: str,
    aspect_ratio: str,
) -> str:
    style = STYLE_PRESETS_BY_ID.get(normalize_style_id(style_id), SELLING_POINT_STYLE_PRESETS[0])
    lang_meta = SELLING_POINT_LANGUAGES.get(lang_code, SELLING_POINT_LANGUAGES["ru"])
    title = str(copy_data.get("title") or "").strip()
    subtitle = str(copy_data.get("subtitle") or "").strip()
    bullets = [str(item).strip() for item in (copy_data.get("bullets") or []) if str(item).strip()][:5]
    badge_size = str(copy_data.get("badge_size") or "").strip()
    badge_highlight = str(copy_data.get("badge_highlight") or "").strip()

    text_lines: list[str] = []
    if title:
        text_lines.append(f'- Main Headline: "{title}"')
    if subtitle:
        text_lines.append(f'- Subtitle / Tag: "{subtitle}"')
    for idx, bullet in enumerate(bullets, start=1):
        text_lines.append(f'- Selling Point {idx}: "{bullet}"')
    if badge_highlight:
        text_lines.append(f'- Highlight Badge: "{badge_highlight}"')
    if badge_size:
        text_lines.append(f'- Size Range Tag: "{badge_size}"')

    text_block = "\n".join(text_lines) if text_lines else "- Keep clean minimal e-commerce framing."

    return (
        f"Create a high-converting Ozon e-commerce product selling-point infographic ({aspect_ratio} aspect ratio) "
        f"in {lang_meta['native']} based strictly on the provided reference product photo.\n\n"
        "FULL-BLEED EDGE-TO-EDGE & SUBJECT FRAMING (CRITICAL):\n"
        "- The photo background MUST fill 100% of the canvas from edge to edge in the exact target aspect ratio.\n"
        "- NEVER add white borders, side margins, frames, letterboxing, or pillarboxing.\n"
        "- Keep the pet + garment prominent (~68-72% of canvas height) in the lower-center, and seamlessly outpaint/extend "
        "the existing room/studio background around the top, left, and right edges so the selling-point typography wraps naturally around the pet.\n\n"
        "STRICT SUBJECT LOCK (HIGHEST PRIORITY):\n"
        "1. Keep the EXACT pet model (breed, face, eyes, fur color, fur texture, pose, expression) and the EXACT "
        "garment/clothing (pattern, fabric texture, colors, buttons, D-ring, trim, decorative details, fit) 100% identical to "
        "the reference photo. Do NOT redraw, alter, recolor, or distort the pet or the clothing.\n"
        "2. Never cover the pet's face, ears, or main garment area with text or badges.\n\n"
        "MOBILE READABILITY & DESIGN HARMONY:\n"
        "- Make the headline and selling-point badges LARGE, BOLD, and effortlessly readable on a smartphone thumbnail.\n"
        "- Harmonize typography and accent colors with the garment's palette.\n\n"
        f"VISUAL STYLE DIRECTION ({style['name']}):\n"
        f"{style['ai_direction']}\n\n"
        f"EXACT VERBATIM {lang_meta['native'].upper()} TEXT TO RENDER (spell every character accurately, including "
        "all Cyrillic letters or Spanish accents; do NOT add any extra unrequested words, prices, watermarks, or gibberish):\n"
        f"{text_block}"
    )


def build_ark_outpaint_prompt(*, aspect_ratio: str, layout_side: str = "right") -> str:
    if layout_side == "left":
        placement = (
            "Position the pet and garment slightly lower-center and slightly to the RIGHT (~56% horizontal center), "
            "leaving generous clean, uncluttered background space at the TOP (~18%) and along the LEFT margin (~28%) "
            "for typography overlays."
        )
    elif layout_side == "right":
        placement = (
            "Position the pet and garment slightly lower-center and slightly to the LEFT (~44% horizontal center), "
            "leaving generous clean, uncluttered background space at the TOP (~18%) and along the RIGHT margin (~28%) "
            "for typography overlays."
        )
    else:
        placement = (
            "Position the pet and garment cleanly in the center-middle, leaving generous clean, uncluttered background "
            "space at the TOP (~18%) and BOTTOM (~18%) for typography overlays."
        )
    return (
        f"Outpaint and subtly zoom out the provided product photo to a {aspect_ratio} full-bleed e-commerce background.\n\n"
        "STRICT SUBJECT LOCK (HIGHEST PRIORITY):\n"
        "1. Keep the EXACT pet model (breed, face, eyes, fur color, pose, expression) and the EXACT garment/clothing "
        "(pattern, fabric texture, colors, buttons, D-ring, trim, fit) 100% identical to the reference photo. "
        "Do NOT redraw, alter, or recolor the pet or clothing.\n"
        "2. Scale the pet+garment down slightly so it occupies ~65% of the canvas height, positioned in the lower-center.\n"
        f"3. {placement}\n\n"
        "SEAMLESS FULL-BLEED BACKGROUND & NO TEXT:\n"
        "- Seamlessly extend the existing room/studio/outdoor environment, lighting, and floor texture to 100% of all four edges.\n"
        "- NEVER add white borders, side margins, frames, letterboxing, or pillarboxing.\n"
        "- Do NOT render any text, letters, numbers, icons, badges, stickers, logos, or watermarks."
    )


# ---------------------------------------------------------------------------
# Precise Zero-Distortion Pillow Renderer (100% original subject pixels)
# ---------------------------------------------------------------------------

_SERIF_BOLD_CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Georgia Bold.ttf", 0),
    ("/usr/share/fonts/dejavu/DejaVuSerif-Bold.ttf", 0),
    ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
]
_SANS_BLACK_CANDIDATES = [
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Black.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
    ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
]
_SANS_BOLD_CANDIDATES = [
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc", 0),
    ("/System/Library/Fonts/SFNS.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
]
_SANS_REG_CANDIDATES = [
    ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", 0),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
]


def _load_font(candidates: list[tuple[str, int]], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path_str, index in candidates:
        p = Path(path_str)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=size, index=index)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _fit_font(draw: ImageDraw.ImageDraw, candidates: list[tuple[str, int]], text: str, max_w: int, start_size: int, min_size: int = 18):
    size = start_size
    while size >= min_size:
        font = _load_font(candidates, size)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_w:
            return font
        size -= 2
    return _load_font(candidates, min_size)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    words = cleaned.split(" ")
    lines: list[str] = []
    cur = ""
    for word in words:
        cand = f"{cur} {word}".strip() if cur else word
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                cur = word
            else:
                # Single word wider than max_w: keep on its own line
                lines.append(word)
                cur = ""
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    elif cur and lines:
        # Append remaining words if we hit max_lines and didn't consume all
        last = f"{lines[-1]} {cur}".strip()
        lines[-1] = last
    return lines[:max_lines]


def _fit_wrapped_font(
    draw: ImageDraw.ImageDraw,
    candidates: list[tuple[str, int]],
    text: str,
    max_w: int,
    max_h: int,
    start_size: int,
    min_size: int = 16,
    max_lines: int = 2,
    line_spacing: float = 1.22,
) -> tuple[Any, list[str], int]:
    size = start_size
    while size >= min_size:
        font = _load_font(candidates, size)
        lines = _wrap_text(draw, text, font, max_w, max_lines=max_lines)
        if not lines:
            return font, [], 0
        widths = [draw.textbbox((0, 0), ln, font=font)[2] - draw.textbbox((0, 0), ln, font=font)[0] for ln in lines]
        line_h = max(14, int(round(size * line_spacing)))
        total_h = line_h * len(lines)
        if max(widths, default=0) <= max_w and total_h <= max_h:
            return font, lines, line_h
        size -= 2
    font = _load_font(candidates, min_size)
    lines = _wrap_text(draw, text, font, max_w, max_lines=max_lines)
    return font, lines, max(14, int(round(min_size * line_spacing)))


def analyze_subject_crowding(source_path: Path, layout_side: str = "right") -> dict[str, Any]:
    """Estimate whether the subject crowds the top headline zone or side bullet zone."""
    with Image.open(source_path) as raw:
        small = raw.convert("RGB").resize((120, 160), Image.Resampling.BILINEAR)
    px = small.load()
    w, h = small.size

    # Sample top-left and top-right corners as background reference
    corner_pts = [(x, y) for x in list(range(0, 10)) + list(range(w - 10, w)) for y in range(0, 10)]
    bg_r = sum(px[x, y][0] for x, y in corner_pts) / len(corner_pts)
    bg_g = sum(px[x, y][1] for x, y in corner_pts) / len(corner_pts)
    bg_b = sum(px[x, y][2] for x, y in corner_pts) / len(corner_pts)

    def _fg_ratio(x0: int, y0: int, x1: int, y1: int) -> float:
        total = 0
        fg = 0
        for y in range(max(0, y0), min(h, y1)):
            for x in range(max(0, x0), min(w, x1)):
                r, g, b = px[x, y]
                dist = abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b)
                if dist > 68:
                    fg += 1
                total += 1
        return fg / max(1, total)

    top_ratio = _fg_ratio(int(w * 0.15), 0, int(w * 0.85), int(h * 0.18))
    if layout_side == "left":
        side_ratio = _fg_ratio(0, int(h * 0.24), int(w * 0.28), int(h * 0.85))
    elif layout_side == "right":
        side_ratio = _fg_ratio(int(w * 0.72), int(h * 0.24), w, int(h * 0.85))
    elif layout_side == "bottom":
        side_ratio = _fg_ratio(int(w * 0.12), int(h * 0.78), int(w * 0.88), h)
    else:
        side_ratio = 0.0

    top_crowded = top_ratio > 0.22
    side_crowded = side_ratio > 0.26
    crowded = top_crowded or side_crowded
    if top_crowded and side_crowded:
        scale_factor = 0.82
    elif crowded:
        scale_factor = 0.86
    else:
        scale_factor = 1.0
    return {
        "crowded": crowded,
        "top_crowded": top_crowded,
        "side_crowded": side_crowded,
        "top_ratio": round(top_ratio, 3),
        "side_ratio": round(side_ratio, 3),
        "scale_factor": scale_factor,
    }


def _prepare_canvas(
    source_path: Path,
    target_size: tuple[int, int],
    *,
    layout_side: str = "none",
    auto_expand: bool = True,
) -> Image.Image:
    w, h = target_size
    with Image.open(source_path) as raw:
        im = raw.convert("RGB")
        src_w, src_h = im.size
        src_ratio = src_w / max(1, src_h)
        dst_ratio = w / max(1, h)
        if abs(src_ratio - dst_ratio) < 0.08:
            # Same or close aspect ratio: 100% full-bleed crisp subject, never shrink into a blurred frame
            if src_ratio > dst_ratio:
                new_w = int(round(src_h * dst_ratio))
                left = max(0, (src_w - new_w) // 2)
                cropped = im.crop((left, 0, left + new_w, src_h))
            else:
                new_h = int(round(src_w / dst_ratio))
                top = max(0, (src_h - new_h) // 2)
                cropped = im.crop((0, top, src_w, top + new_h))
            return cropped.resize((w, h), Image.Resampling.LANCZOS).convert("RGBA")

        # Cross-ratio (e.g. 1:1 -> 3:4): keep subject at maximum width/height (zoom=1.0) and smoothly blend extended edges
        bg = im.resize((w, h), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(52)).convert("RGBA")
        veil = Image.new("RGBA", (w, h), (248, 245, 240, 36))
        bg = Image.alpha_composite(bg, veil)

        base_scale = min(w / src_w, h / src_h)
        fg_w = max(1, int(round(src_w * base_scale)))
        fg_h = max(1, int(round(src_h * base_scale)))
        fg = im.resize((fg_w, fg_h), Image.Resampling.LANCZOS).convert("RGBA")

        rem_x = max(0, w - fg_w)
        rem_y = max(0, h - fg_h)
        if layout_side == "bottom":
            pos_x = rem_x // 2
            pos_y = int(rem_y * 0.36)
        elif layout_side in {"left", "right"}:
            pos_x = rem_x // 2
            pos_y = rem_y
        else:
            pos_x = rem_x // 2
            pos_y = rem_y // 2

        from PIL import ImageChops
        mask = Image.new("L", (fg_w, fg_h), 255)
        feather = max(24, int(min(fg_w, fg_h) * 0.10))
        if pos_y > 0:
            my = Image.new("L", (fg_w, fg_h), 255)
            dy = ImageDraw.Draw(my)
            for i in range(feather):
                dy.line([(0, i), (fg_w, i)], fill=int(255 * (i / feather)))
            mask = ImageChops.darker(mask, my)
        if pos_y + fg_h < h:
            my2 = Image.new("L", (fg_w, fg_h), 255)
            dy2 = ImageDraw.Draw(my2)
            for i in range(feather):
                dy2.line([(0, fg_h - 1 - i), (fg_w, fg_h - 1 - i)], fill=int(255 * (i / feather)))
            mask = ImageChops.darker(mask, my2)
        if pos_x > 0:
            mx = Image.new("L", (fg_w, fg_h), 255)
            dx = ImageDraw.Draw(mx)
            for i in range(feather):
                dx.line([(i, 0), (i, fg_h)], fill=int(255 * (i / feather)))
            mask = ImageChops.darker(mask, mx)
        if pos_x + fg_w < w:
            mx2 = Image.new("L", (fg_w, fg_h), 255)
            dx2 = ImageDraw.Draw(mx2)
            for i in range(feather):
                dx2.line([(fg_w - 1 - i, 0), (fg_w - 1 - i, fg_h)], fill=int(255 * (i / feather)))
            mask = ImageChops.darker(mask, mx2)
        fg.putalpha(mask)
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        layer.paste(fg, (pos_x, pos_y))
        return Image.alpha_composite(bg, layer)


def _add_gradient(img: Image.Image, y0: int, y1: int, rgb: tuple[int, int, int], a0: int, a1: int) -> Image.Image:
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    span = max(1, y1 - y0)
    for y in range(max(0, y0), min(h, y1)):
        t = (y - y0) / span
        alpha = int(a0 + (a1 - a0) * (t ** 1.25))
        draw.line([(0, y), (w, y)], fill=(*rgb, max(0, min(255, alpha))))
    return Image.alpha_composite(img, overlay)


def _draw_soft_shadow_roundrect(
    img: Image.Image,
    box: tuple[int, int, int, int],
    radius: int,
    fill_rgba: tuple[int, int, int, int],
    border_rgba: tuple[int, int, int, int] | None = None,
    border_w: int = 2,
    shadow_alpha: int = 44,
    shadow_offset: tuple[int, int] = (0, 6),
    shadow_blur: int = 14,
) -> Image.Image:
    w, h = img.size
    x0, y0, x1, y1 = box
    if shadow_alpha > 0:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(
            [x0 + shadow_offset[0], y0 + shadow_offset[1], x1 + shadow_offset[0], y1 + shadow_offset[1]],
            radius=radius,
            fill=(18, 16, 20, shadow_alpha),
        )
        sh = sh.filter(ImageFilter.GaussianBlur(shadow_blur))
        img = Image.alpha_composite(img, sh)
    fg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(fg).rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=fill_rgba,
        outline=border_rgba,
        width=border_w if border_rgba else 0,
    )
    return Image.alpha_composite(img, fg)


def _draw_soft_shadow_circle(
    img: Image.Image,
    cx: int,
    cy: int,
    r: int,
    fill_rgba: tuple[int, int, int, int],
    border_rgba: tuple[int, int, int, int] | None = None,
    border_w: int = 2,
    shadow_alpha: int = 46,
) -> Image.Image:
    return _draw_soft_shadow_roundrect(
        img,
        (cx - r, cy - r, cx + r, cy + r),
        radius=r,
        fill_rgba=fill_rgba,
        border_rgba=border_rgba,
        border_w=border_w,
        shadow_alpha=shadow_alpha,
        shadow_offset=(0, 5),
        shadow_blur=12,
    )


def _draw_dashed_roundrect(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    radius: int,
    color: tuple[int, int, int, int],
    width: int = 2,
    dash: int = 10,
    gap: int = 8,
) -> None:
    x0, y0, x1, y1 = box
    # Top and bottom straight segments
    x = x0 + radius
    while x < x1 - radius:
        nx = min(x + dash, x1 - radius)
        draw.line([(x, y0), (nx, y0)], fill=color, width=width)
        draw.line([(x, y1), (nx, y1)], fill=color, width=width)
        x += dash + gap
    # Left and right straight segments
    y = y0 + radius
    while y < y1 - radius:
        ny = min(y + dash, y1 - radius)
        draw.line([(x0, y), (x0, ny)], fill=color, width=width)
        draw.line([(x1, y), (x1, ny)], fill=color, width=width)
        y += dash + gap
    # Corner arcs
    d = radius * 2
    draw.arc([x0, y0, x0 + d, y0 + d], start=180, end=270, fill=color, width=width)
    draw.arc([x1 - d, y0, x1, y0 + d], start=270, end=360, fill=color, width=width)
    draw.arc([x0, y1 - d, x0 + d, y1], start=90, end=180, fill=color, width=width)
    draw.arc([x1 - d, y1 - d, x1, y1], start=0, end=90, fill=color, width=width)


def _draw_frosted_box(
    img: Image.Image,
    box: tuple[int, int, int, int],
    radius: int,
    fill_rgba: tuple[int, int, int, int],
    border_rgba: tuple[int, int, int, int] | None = None,
    border_w: int = 2,
    blur: int = 18,
) -> Image.Image:
    w, h = img.size
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    if x1 <= x0 or y1 <= y0:
        return img
    crop = img.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(blur))
    mask = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, x1 - x0 - 1, y1 - y0 - 1], radius=radius, fill=255)
    out = img.copy()
    out.paste(crop, (x0, y0), mask)
    tint = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(tint).rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=fill_rgba,
        outline=border_rgba,
        width=border_w if border_rgba else 0,
    )
    return Image.alpha_composite(out, tint)


def _draw_centered(draw: ImageDraw.ImageDraw, width: int, y: int, text: str, font, fill, *, stroke_width: int = 0, stroke_fill=None) -> int:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    tw = bbox[2] - bbox[0]
    draw.text(((width - tw) / 2, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)
    return bbox[3] - bbox[1]


def _draw_centered_lines(
    draw: ImageDraw.ImageDraw,
    cx: float,
    y_top: float,
    lines: list[str],
    font,
    line_h: int,
    fill,
    *,
    stroke_width: int = 0,
    stroke_fill=None,
) -> None:
    for idx, line in enumerate(lines):
        bb = draw.textbbox((0, 0), line, font=font, stroke_width=stroke_width)
        tw = bb[2] - bb[0]
        draw.text((cx - tw / 2, y_top + idx * line_h), line, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)


def _classify_icon_kind(text: str, idx: int) -> str:
    low = str(text or "").lower()
    if any(k in low for k in ("кольц", "повод", "шле", "d-ring", "leash", "harness", "correa", "anilla", "牵引", "d环", "扣")):
        return "ring"
    if any(k in low for k in ("влаг", "промок", "дожд", "вод", "water", "rain", "lluvia", "agua", "防水", "防泼", "湿")):
        return "water"
    if any(k in low for k in ("светоотраж", "ноч", "безопас", "reflect", "night", "safe", "reflectante", "反光", "夜")):
        return "reflect"
    if any(k in low for k in ("тепл", "мороз", "согрев", "градус", "термо", "warm", "heat", "cold", "thermal", "cálid", "térmic", "温", "暖", "热", "零下")):
        return "temp"
    if any(k in low for k in ("пояс", "ветер", "регулир", "утяж", "воздух", "wind", "adjust", "waist", "viento", "cintura", "风", "调节", "腰", "松紧")):
        return "wind"
    if any(k in low for k in ("собак", "кош", "питом", "пород", "мальчик", "девоч", "dog", "cat", "pet", "breed", "perro", "gato", "猫", "狗", "宠", "犬")):
        return "pet"
    if any(k in low for k in ("посадк", "крой", "надева", "лекал", "размер", "fit", "cut", "ajuste", "corte", "版型", "贴合", "穿")):
        return "fit"
    if any(k in low for k in ("мягк", "ткан", "материал", "флис", "плюш", "хлоп", "soft", "fabric", "fleece", "cotton", "suave", "tela", "棉", "绒", "面料", "软")):
        return "fabric"
    if any(k in low for k in ("живот", "комфорт", "нежно", "удобн", "cozy", "comfort", "belly", "cómod", "护肚", "舒适")):
        return "heart"
    if any(k in low for k in ("зим", "снег", "winter", "snow", "invierno", "冬", "雪")):
        return "snow"
    return ("temp", "ring", "wind", "pet")[idx % 4]


def _draw_semantic_icon(
    canvas: Image.Image,
    kind: str,
    cx: int,
    cy: int,
    size: int,
    color: tuple[int, int, int, int],
) -> None:
    """Render crisp 2x supersampled minimalist vector icon centered at (cx, cy)."""
    ss = max(32, size * 2)
    icon = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    c = ss / 2.0
    r = ss * 0.36
    lw = max(3, int(round(ss * 0.068)))

    if kind == "temp":
        # Thermometer
        stem_w = r * 0.28
        d.rounded_rectangle([c - stem_w, c - r * 0.92, c + stem_w, c + r * 0.48], radius=int(stem_w), outline=color, width=lw)
        br = r * 0.42
        d.ellipse([c - br, c + r * 0.20, c + br, c + r * 0.20 + br * 2], fill=color)
        d.line([(c, c - r * 0.55), (c, c + r * 0.45)], fill=color, width=lw)
        # Heat/tick marks on right
        for ty in (-0.65, -0.30, 0.05):
            d.line([(c + r * 0.45, c + r * ty), (c + r * 0.72, c + r * ty)], fill=color, width=max(2, lw - 1))
    elif kind == "ring":
        # Leash D-ring / carabiner clasp
        d.arc([c - r * 0.72, c - r * 0.75, c + r * 0.72, c + r * 0.45], start=180, end=360, fill=color, width=lw)
        d.line([(c - r * 0.72, c - r * 0.15), (c - r * 0.72, c + r * 0.35)], fill=color, width=lw)
        d.line([(c + r * 0.72, c - r * 0.15), (c + r * 0.72, c + r * 0.35)], fill=color, width=lw)
        d.line([(c - r * 0.72, c + r * 0.35), (c + r * 0.72, c + r * 0.35)], fill=color, width=lw)
        d.line([(c, c - r * 0.75), (c, c + r * 0.85)], fill=color, width=lw)
        d.rounded_rectangle([c - r * 0.22, c + r * 0.35, c + r * 0.22, c + r * 0.85], radius=int(r * 0.12), outline=color, width=lw)
    elif kind == "wind":
        # Adjustable / wind protection waves
        for dy, x_end in [(-0.42, 0.75), (0.02, 0.90), (0.46, 0.62)]:
            yy = c + r * dy
            d.line([(c - r * 0.85, yy), (c + r * x_end, yy)], fill=color, width=lw)
            arc_r = r * 0.22
            if dy <= 0.05:
                d.arc([c + r * x_end - arc_r, yy - arc_r * 2, c + r * x_end + arc_r, yy], start=270, end=90, fill=color, width=lw)
            else:
                d.arc([c + r * x_end - arc_r, yy, c + r * x_end + arc_r, yy + arc_r * 2], start=270, end=90, fill=color, width=lw)
    elif kind == "water":
        # Water droplet
        d.polygon([(c, c - r * 0.88), (c - r * 0.64, c + r * 0.12), (c + r * 0.64, c + r * 0.12)], outline=color, fill=None)
        d.line([(c, c - r * 0.88), (c - r * 0.60, c + r * 0.08)], fill=color, width=lw)
        d.line([(c, c - r * 0.88), (c + r * 0.60, c + r * 0.08)], fill=color, width=lw)
        d.arc([c - r * 0.63, c - r * 0.38, c + r * 0.63, c + r * 0.86], start=0, end=180, fill=color, width=lw)
    elif kind == "reflect":
        # Glowing sun/reflective burst
        d.line([(c - r * 0.78, c + r * 0.22), (c + r * 0.78, c + r * 0.22)], fill=color, width=lw)
        d.arc([c - r * 0.45, c - r * 0.22, c + r * 0.45, c + r * 0.66], start=180, end=360, fill=color, width=lw)
        for ang_x, ang_y in [(0, -1), (-0.75, -0.65), (0.75, -0.65)]:
            d.line([(c + ang_x * r * 0.48, c + ang_y * r * 0.48 - r * 0.05), (c + ang_x * r * 0.86, c + ang_y * r * 0.86 - r * 0.05)], fill=color, width=lw)
    elif kind == "fit":
        # Vest / garment silhouette
        pts = [
            (c - r * 0.48, c - r * 0.78),
            (c - r * 0.18, c - r * 0.78),
            (c, c - r * 0.48),
            (c + r * 0.18, c - r * 0.78),
            (c + r * 0.48, c - r * 0.78),
            (c + r * 0.76, c - r * 0.28),
            (c + r * 0.56, c + r * 0.82),
            (c - r * 0.56, c + r * 0.82),
            (c - r * 0.76, c - r * 0.28),
        ]
        d.polygon(pts, outline=color, width=lw)
    elif kind == "pet":
        # Paw print
        d.ellipse([c - r * 0.46, c - r * 0.08, c + r * 0.46, c + r * 0.72], fill=color)
        for dx, dy in [(-0.58, -0.35), (-0.20, -0.68), (0.20, -0.68), (0.58, -0.35)]:
            tr = r * 0.18
            d.ellipse([c + dx * r - tr, c + dy * r - tr, c + dx * r + tr, c + dy * r + tr], fill=color)
    elif kind == "fabric":
        # Fluffy cloud / cotton
        d.ellipse([c - r * 0.85, c - r * 0.28, c + r * 0.05, c + r * 0.52], outline=color, width=lw)
        d.ellipse([c - r * 0.45, c - r * 0.68, c + r * 0.45, c + r * 0.22], outline=color, width=lw)
        d.ellipse([c - r * 0.05, c - r * 0.28, c + r * 0.85, c + r * 0.52], outline=color, width=lw)
    elif kind == "heart":
        # Warm heart
        d.ellipse([c - r * 0.76, c - r * 0.58, c + r * 0.04, c + r * 0.18], fill=color)
        d.ellipse([c - r * 0.04, c - r * 0.58, c + r * 0.76, c + r * 0.18], fill=color)
        d.polygon([(c - r * 0.72, c - r * 0.06), (c + r * 0.72, c - r * 0.06), (c, c + r * 0.78)], fill=color)
    else:
        # Snowflake
        for dx, dy in [(1, 0), (0, 1), (0.72, 0.72), (0.72, -0.72)]:
            d.line([(c - dx * r * 0.85, c - dy * r * 0.85), (c + dx * r * 0.85, c + dy * r * 0.85)], fill=color, width=lw)
        d.ellipse([c - r * 0.14, c - r * 0.14, c + r * 0.14, c + r * 0.14], fill=color)

    resized = icon.resize((size, size), Image.Resampling.LANCZOS)
    canvas.alpha_composite(resized, (int(round(cx - size / 2)), int(round(cy - size / 2))))


def render_selling_point_precise(
    *,
    source_path: Path,
    output_path: Path,
    copy_data: Mapping[str, Any],
    style_id: str,
    aspect_ratio: str,
    auto_expand: bool = True,
    lang_code: str = "ru",
) -> Path:
    ratio_cfg = SELLING_POINT_ASPECT_RATIOS[normalize_aspect_ratio(aspect_ratio)]
    w, h = ratio_cfg["precise_size"]
    style = normalize_style_id(style_id)
    layout_side = str(STYLE_PRESETS_BY_ID.get(style, {}).get("layout_side") or "right")
    if render_selling_point_html(
        source_path=source_path,
        output_path=output_path,
        copy_data=copy_data,
        style_id=style,
        width=w,
        height=h,
        lang_code=lang_code,
    ):
        return output_path
    img = _prepare_canvas(source_path, (w, h), layout_side=layout_side, auto_expand=auto_expand)

    title = str(copy_data.get("title") or "").strip()
    subtitle = str(copy_data.get("subtitle") or "").strip()
    bullets = [str(item).strip() for item in (copy_data.get("bullets") or []) if str(item).strip()][:4]
    badge_size = str(copy_data.get("badge_size") or "").strip()
    badge_highlight = str(copy_data.get("badge_highlight") or "").strip()

    scale = min(w, h) / 1200.0
    pad_x = int(round(w * 0.055))
    safe_w = w - pad_x * 2

    if style == "ozon_right_clean":
        # Ref 1: 100% full-bleed subject + huge top title + large right-side white circles & bold labels
        img = _add_gradient(img, 0, int(h * 0.20), (252, 249, 244), 220, 0)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.026)
        if title:
            f_title = _fit_font(draw, _SANS_BLACK_CANDIDATES, title, int(safe_w * 0.96), int(96 * scale), min_size=48)
            th = _draw_centered(draw, w, y_cursor, title, f_title, (46, 31, 56, 255), stroke_width=4, stroke_fill=(255, 255, 255, 235))
            y_cursor += th + int(16 * scale)
        if subtitle:
            f_sub = _fit_font(draw, _SANS_BOLD_CANDIDATES, subtitle, int(safe_w * 0.94), int(44 * scale), min_size=26)
            _draw_centered(draw, w, y_cursor, subtitle, f_sub, (62, 46, 74, 252), stroke_width=3, stroke_fill=(255, 255, 255, 220))

        if bullets:
            items = bullets[:3]
            col_cx = int(w * 0.81)
            max_txt_w = int(w * 0.35)
            circle_r = int(68 * scale)
            icon_sz = int(72 * scale)
            top_y = int(h * 0.245)
            avail_h = int(h * 0.64)
            slot_h = avail_h // max(1, len(items))
            for idx, item in enumerate(items):
                cy = top_y + idx * slot_h + circle_r + int(4 * scale)
                img = _draw_soft_shadow_circle(img, col_cx, cy, circle_r, (255, 255, 255, 250), (232, 224, 236, 230), 2, shadow_alpha=46)
                _draw_semantic_icon(img, _classify_icon_kind(item, idx), col_cx, cy, icon_sz, (74, 53, 86, 255))
                draw = ImageDraw.Draw(img)
                font_b, lines, line_h = _fit_wrapped_font(
                    draw, _SANS_BLACK_CANDIDATES, item, max_txt_w, int(112 * scale), int(42 * scale), min_size=26, max_lines=2
                )
                txt_y = cy + circle_r + int(14 * scale)
                _draw_centered_lines(
                    draw, col_cx, txt_y, lines, font_b, line_h, (38, 24, 46, 255), stroke_width=5, stroke_fill=(255, 255, 255, 245)
                )
                if idx < len(items) - 1:
                    div_y = top_y + (idx + 1) * slot_h - int(4 * scale)
                    draw.line([(col_cx - int(44 * scale), div_y), (col_cx + int(44 * scale), div_y)], fill=(110, 92, 122, 190), width=3)

    elif style == "ozon_cream_cute":
        # Ref 5: 100% full-bleed subject + huge cocoa headline + large left circular badges + big dashed size tag
        img = _add_gradient(img, 0, int(h * 0.22), (253, 248, 242), 205, 0)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.020)
        if title:
            t_up = title.upper()
            f_title = _fit_font(draw, _SANS_BLACK_CANDIDATES, t_up, int(safe_w * 0.96), int(145 * scale), min_size=58)
            th = _draw_centered(draw, w, y_cursor, t_up, f_title, (74, 44, 29, 255), stroke_width=max(5, int(12 * scale)), stroke_fill=(255, 255, 255, 250))
            y_cursor += th + int(16 * scale)
        if subtitle:
            s_up = subtitle.upper()
            f_sub = _fit_font(draw, _SANS_BLACK_CANDIDATES, s_up, int(safe_w * 0.88), int(44 * scale), min_size=24)
            bb = draw.textbbox((0, 0), s_up, font=f_sub)
            bw = min(int(safe_w * 0.95), (bb[2] - bb[0]) + int(76 * scale))
            bh = int(68 * scale)
            img = _draw_soft_shadow_roundrect(
                img,
                (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh),
                bh // 2,
                (244, 217, 198, 246),
                (255, 255, 255, 230),
                2,
                shadow_alpha=32,
            )
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + (bh - (bb[3] - bb[1])) / 2 - bb[1], s_up, f_sub, (74, 44, 29, 255))

        if bullets:
            items = bullets[:3]
            col_cx = int(w * 0.175)
            circle_r = int(126 * scale)
            icon_sz = int(76 * scale)
            top_y = int(h * 0.245)
            avail_h = int(h * 0.66)
            slot_h = avail_h // max(1, len(items))
            for idx, item in enumerate(items):
                cy = top_y + idx * slot_h + circle_r
                img = _draw_soft_shadow_circle(img, col_cx, cy, circle_r, (255, 253, 250, 250), (234, 212, 192, 242), 3, shadow_alpha=48)
                _draw_semantic_icon(img, _classify_icon_kind(item, idx), col_cx, cy - int(40 * scale), icon_sz, (92, 60, 44, 255))
                draw = ImageDraw.Draw(img)
                font_b, lines, line_h = _fit_wrapped_font(
                    draw, _SANS_BLACK_CANDIDATES, item.upper(), int(circle_r * 1.72), int(86 * scale), int(34 * scale), min_size=22, max_lines=2
                )
                _draw_centered_lines(draw, col_cx, cy + int(16 * scale), lines, font_b, line_h, (74, 44, 29, 255))

        if badge_size:
            bx1 = int(w * 0.965)
            bx0 = int(w * 0.665)
            by0 = int(h * 0.265)
            by1 = by0 + int(172 * scale)
            img = _draw_soft_shadow_roundrect(img, (bx0, by0, bx1, by1), int(34 * scale), (235, 211, 190, 248), None, 0, shadow_alpha=44)
            draw = ImageDraw.Draw(img)
            _draw_dashed_roundrect(draw, (bx0 + 8, by0 + 8, bx1 - 8, by1 - 8), int(26 * scale), (122, 86, 66, 225), width=3)
            f_lbl = _load_font(_SANS_BLACK_CANDIDATES, int(28 * scale))
            lbl = size_badge_label(lang_code, "colon")
            lbb = draw.textbbox((0, 0), lbl, font=f_lbl)
            draw.text((bx0 + (bx1 - bx0 - (lbb[2] - lbb[0])) / 2, by0 + int(20 * scale)), lbl, font=f_lbl, fill=(92, 60, 44, 255))
            f_sz = _fit_font(draw, _SANS_BLACK_CANDIDATES, badge_size, int(bx1 - bx0 - 34 * scale), int(78 * scale), min_size=38)
            sbb = draw.textbbox((0, 0), badge_size, font=f_sz)
            draw.text((bx0 + (bx1 - bx0 - (sbb[2] - sbb[0])) / 2, by0 + int(66 * scale)), badge_size, font=f_sz, fill=(64, 38, 26, 255))

    elif style == "ozon_winter_badge":
        # Ref 2: 100% full-bleed subject + huge crimson winter banner + big left pills + huge right temp & size cards
        img = _add_gradient(img, 0, int(h * 0.20), (248, 250, 252), 165, 0)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.020)
        if title:
            f_title = _fit_font(draw, _SANS_BLACK_CANDIDATES, title, int(safe_w * 0.88), int(112 * scale), min_size=48)
            bb = draw.textbbox((0, 0), title, font=f_title)
            bw = min(int(safe_w * 0.96), (bb[2] - bb[0]) + int(104 * scale))
            bh = (bb[3] - bb[1]) + int(42 * scale)
            img = _draw_soft_shadow_roundrect(
                img, (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh), int(34 * scale), (200, 30, 43, 250), (255, 255, 255, 190), 3, shadow_alpha=52
            )
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + (bh - (bb[3] - bb[1])) / 2 - bb[1], title, f_title, (255, 255, 255, 255))
            y_cursor += bh + int(8 * scale)
        if subtitle:
            s_up = subtitle.upper()
            f_sub = _fit_font(draw, _SANS_BLACK_CANDIDATES, s_up, int(safe_w * 0.82), int(44 * scale), min_size=24)
            bb = draw.textbbox((0, 0), s_up, font=f_sub)
            bw = min(int(safe_w * 0.94), (bb[2] - bb[0]) + int(80 * scale))
            bh = int(68 * scale)
            img = _draw_soft_shadow_roundrect(
                img, (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh), bh // 2, (255, 255, 252, 252), (229, 231, 235, 230), 2, shadow_alpha=42
            )
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + (bh - (bb[3] - bb[1])) / 2 - bb[1], s_up, f_sub, (31, 41, 55, 255))

        if bullets:
            items = bullets[:3]
            col_cx = int(w * 0.21)
            pill_w = int(w * 0.36)
            pill_h = int(110 * scale)
            cr = int(52 * scale)
            top_y = int(h * 0.255)
            avail_h = int(h * 0.64)
            slot_h = avail_h // max(1, len(items))
            for idx, item in enumerate(items):
                cy = top_y + idx * slot_h + cr
                py0 = cy + cr - int(12 * scale)
                box = (col_cx - pill_w // 2, py0, col_cx + pill_w // 2, py0 + pill_h)
                img = _draw_soft_shadow_roundrect(img, box, pill_h // 2, (255, 255, 255, 250), (229, 231, 235, 230), 2, shadow_alpha=44)
                img = _draw_soft_shadow_circle(img, col_cx, cy, cr, (200, 30, 43, 252), (255, 255, 255, 245), 4, shadow_alpha=40)
                _draw_semantic_icon(img, _classify_icon_kind(item, idx), col_cx, cy, int(54 * scale), (255, 255, 255, 255))
                draw = ImageDraw.Draw(img)
                font_b, lines, line_h = _fit_wrapped_font(
                    draw, _SANS_BLACK_CANDIDATES, item, pill_w - int(34 * scale), pill_h - int(14 * scale), int(36 * scale), min_size=23, max_lines=2
                )
                txt_total_h = line_h * len(lines)
                _draw_centered_lines(draw, col_cx, py0 + (pill_h - txt_total_h) / 2 - 2, lines, font_b, line_h, (31, 41, 55, 255))

        ry = int(h * 0.265)
        if badge_highlight:
            rx0, rx1 = int(w * 0.615), int(w * 0.965)
            rh = int(148 * scale)
            img = _draw_soft_shadow_roundrect(img, (rx0, ry, rx1, ry + rh), rh // 2, (200, 30, 43, 250), (255, 255, 255, 205), 3, shadow_alpha=48)
            _draw_semantic_icon(img, "snow", rx0 + int(52 * scale), ry + rh // 2, int(56 * scale), (255, 255, 255, 250))
            draw = ImageDraw.Draw(img)
            f_hi = _fit_font(draw, _SANS_BLACK_CANDIDATES, badge_highlight, int(rx1 - rx0 - 112 * scale), int(76 * scale), min_size=36)
            hbb = draw.textbbox((0, 0), badge_highlight, font=f_hi)
            draw.text((rx0 + int(96 * scale), ry + (rh - (hbb[3] - hbb[1])) / 2 - hbb[1]), badge_highlight, font=f_hi, fill=(255, 255, 255, 255))
            ry += rh + int(24 * scale)

        if badge_size:
            rx0, rx1 = int(w * 0.645), int(w * 0.965)
            rh = int(142 * scale)
            img = _draw_soft_shadow_roundrect(img, (rx0, ry, rx1, ry + rh), int(32 * scale), (255, 255, 255, 252), (229, 231, 235, 230), 2, shadow_alpha=42)
            draw = ImageDraw.Draw(img)
            lbl = size_badge_label(lang_code, "plural")
            f_lbl = _load_font(_SANS_BLACK_CANDIDATES, int(30 * scale))
            lbb = draw.textbbox((0, 0), lbl, font=f_lbl)
            draw.text((rx0 + (rx1 - rx0 - (lbb[2] - lbb[0])) / 2, ry + int(14 * scale)), lbl, font=f_lbl, fill=(31, 41, 55, 255))
            f_sz = _fit_font(draw, _SANS_BLACK_CANDIDATES, badge_size, int(rx1 - rx0 - 28 * scale), int(72 * scale), min_size=34)
            sbb = draw.textbbox((0, 0), badge_size, font=f_sz)
            draw.text((rx0 + (rx1 - rx0 - (sbb[2] - sbb[0])) / 2, ry + int(54 * scale)), badge_size, font=f_sz, fill=(200, 30, 43, 255))

    elif style == "ozon_outdoor_pro":
        # Ref 3: 100% full-bleed subject + huge navy headline + orange pill + large left-column feature cards
        img = _add_gradient(img, 0, int(h * 0.22), (244, 247, 251), 215, 0)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.018)
        if title:
            t_up = title.upper()
            f_title = _fit_font(draw, _SANS_BLACK_CANDIDATES, t_up, int(safe_w * 0.96), int(148 * scale), min_size=56)
            th = _draw_centered(draw, w, y_cursor, t_up, f_title, (22, 43, 73, 255), stroke_width=max(4, int(6 * scale)), stroke_fill=(255, 255, 255, 240))
            y_cursor += th + int(16 * scale)
        if subtitle:
            s_up = subtitle.upper()
            f_sub = _fit_font(draw, _SANS_BLACK_CANDIDATES, s_up, int(safe_w * 0.82), int(44 * scale), min_size=24)
            bb = draw.textbbox((0, 0), s_up, font=f_sub)
            bw = min(int(safe_w * 0.92), (bb[2] - bb[0]) + int(76 * scale))
            bh = int(66 * scale)
            img = _draw_soft_shadow_roundrect(
                img, (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh), int(14 * scale), (234, 88, 12, 250), None, 0, shadow_alpha=40
            )
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + (bh - (bb[3] - bb[1])) / 2 - bb[1], s_up, f_sub, (255, 255, 255, 255))

        lx0 = int(w * 0.03)
        lx1 = int(w * 0.48)
        ly = int(h * 0.25)
        if badge_size:
            sh_box = int(88 * scale)
            img = _draw_soft_shadow_roundrect(img, (lx0, ly, lx1 - int(20 * scale), ly + sh_box), int(14 * scale), (234, 88, 12, 248), None, 0, shadow_alpha=38)
            draw = ImageDraw.Draw(img)
            sz_txt = f"{size_badge_label(lang_code, 'upper_plural')}  {badge_size}".upper()
            f_sz = _fit_font(draw, _SANS_BLACK_CANDIDATES, sz_txt, int(lx1 - lx0 - 48 * scale), int(40 * scale), min_size=22)
            sbb = draw.textbbox((0, 0), sz_txt, font=f_sz)
            draw.text((lx0 + (lx1 - int(20 * scale) - lx0 - (sbb[2] - sbb[0])) / 2, ly + (sh_box - (sbb[3] - sbb[1])) / 2 - sbb[1]), sz_txt, font=f_sz, fill=(255, 255, 255, 255))
            ly += sh_box + int(22 * scale)

        if bullets:
            items = bullets[:3]
            card_h = int(132 * scale)
            gap = int(20 * scale)
            icon_box = int(102 * scale)
            for idx, item in enumerate(items):
                img = _draw_soft_shadow_roundrect(
                    img, (lx0, ly, lx1, ly + card_h), int(16 * scale), (255, 255, 255, 242), (226, 232, 240, 230), 2, shadow_alpha=38
                )
                ib_x0 = lx0 + int(12 * scale)
                ib_y0 = ly + (card_h - icon_box) // 2
                img = _draw_soft_shadow_roundrect(
                    img, (ib_x0, ib_y0, ib_x0 + icon_box, ib_y0 + icon_box), int(14 * scale), (194, 65, 12, 252), (255, 255, 255, 140), 2, shadow_alpha=28
                )
                _draw_semantic_icon(img, _classify_icon_kind(item, idx), ib_x0 + icon_box // 2, ib_y0 + icon_box // 2, int(60 * scale), (255, 255, 255, 255))
                draw = ImageDraw.Draw(img)
                tx0 = ib_x0 + icon_box + int(18 * scale)
                font_b, lines, line_h = _fit_wrapped_font(
                    draw, _SANS_BLACK_CANDIDATES, item.upper(), lx1 - tx0 - int(14 * scale), card_h - int(14 * scale), int(38 * scale), min_size=24, max_lines=2
                )
                ty = ly + (card_h - line_h * len(lines)) / 2 - 3
                for li, ln in enumerate(lines):
                    draw.text((tx0, ty + li * line_h), ln, font=font_b, fill=(22, 43, 73, 255))
                ly += card_h + gap

        if badge_highlight:
            bh_box = int(84 * scale)
            by = max(ly + int(8 * scale), int(h * 0.86))
            if by + bh_box <= int(h * 0.965):
                img = _draw_soft_shadow_roundrect(img, (lx0, by, lx1, by + bh_box), int(14 * scale), (234, 88, 12, 250), None, 0, shadow_alpha=40)
                _draw_semantic_icon(img, "water", lx0 + int(44 * scale), by + bh_box // 2, int(44 * scale), (255, 255, 255, 255))
                draw = ImageDraw.Draw(img)
                hi_up = badge_highlight.upper()
                f_hi = _fit_font(draw, _SANS_BLACK_CANDIDATES, hi_up, lx1 - lx0 - int(92 * scale), int(40 * scale), min_size=22)
                hbb = draw.textbbox((0, 0), hi_up, font=f_hi)
                draw.text((lx0 + int(80 * scale), by + (bh_box - (hbb[3] - hbb[1])) / 2 - hbb[1]), hi_up, font=f_hi, fill=(255, 255, 255, 255))

    else:
        # editorial (Brand Editorial Lookbook)
        img = _add_gradient(img, 0, int(h * 0.22), (245, 238, 228), 224, 0)
        img = _add_gradient(img, int(h * 0.72), h, (34, 24, 18), 0, 224)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.030)
        if title:
            t_up = title.upper()
            f_title = _fit_font(draw, _SERIF_BOLD_CANDIDATES, t_up, int(safe_w * 0.94), int(80 * scale), min_size=36)
            th = _draw_centered(draw, w, y_cursor, t_up, f_title, (42, 28, 19, 255))
            y_cursor += th + int(16 * scale)
        if subtitle:
            s_up = subtitle.upper()
            draw.line([(w // 2 - int(140 * scale), y_cursor), (w // 2 + int(140 * scale), y_cursor)], fill=(176, 134, 86, 225), width=2)
            y_cursor += int(14 * scale)
            f_sub = _fit_font(draw, _SANS_BOLD_CANDIDATES, s_up, int(safe_w * 0.85), int(34 * scale), min_size=20)
            _draw_centered(draw, w, y_cursor, s_up, f_sub, (95, 68, 46, 245))
        if bullets:
            panel_h = int(148 * scale)
            y0 = h - int(h * 0.045) - panel_h
            y1 = h - int(h * 0.045)
            img = _draw_frosted_box(img, (pad_x, y0, w - pad_x, y1), int(18 * scale), (250, 245, 238, 218), (186, 150, 108, 185), 2, 20)
            draw = ImageDraw.Draw(img)
            cols = len(bullets)
            col_w = (w - pad_x * 2) / max(1, cols)
            for idx, item in enumerate(bullets):
                cx = int(pad_x + col_w * idx + col_w / 2)
                if idx > 0:
                    xd = int(pad_x + col_w * idx)
                    draw.line([(xd, y0 + int(24 * scale)), (xd, y1 - int(24 * scale))], fill=(186, 150, 108, 125), width=2)
                font_b, lines, line_h = _fit_wrapped_font(
                    draw, _SANS_BOLD_CANDIDATES, item, int(col_w - 28 * scale), panel_h - int(20 * scale), int(26 * scale), min_size=15, max_lines=2
                )
                _draw_centered_lines(draw, cx, y0 + (panel_h - line_h * len(lines)) / 2 - 2, lines, font_b, line_h, (42, 28, 19, 255))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(output_path, format="JPEG", quality=94, optimize=True)
    return output_path


def detect_solid_margin_violation(image_path: Path, max_margin_ratio: float = 0.04) -> str:
    """Detect unintended solid white/black side or top/bottom borders (e.g. non-full-bleed AI outputs)."""
    with Image.open(image_path) as raw:
        im = raw.convert("RGB")
        w, h = im.size
        if w < 100 or h < 100:
            return ""
        px = im.load()

        def _is_solid_col(x: int) -> str | None:
            samples = [px[x, y] for y in range(0, h, max(1, h // 48))]
            lums = [(r + g + b) / 3.0 for r, g, b in samples]
            avg = sum(lums) / len(lums)
            spread = max(lums) - min(lums)
            if avg >= 246.0 and spread <= 12.0:
                return "white"
            if avg <= 10.0 and spread <= 12.0:
                return "black"
            return None

        def _is_solid_row(y: int) -> str | None:
            samples = [px[x, y] for x in range(0, w, max(1, w // 48))]
            lums = [(r + g + b) / 3.0 for r, g, b in samples]
            avg = sum(lums) / len(lums)
            spread = max(lums) - min(lums)
            if avg >= 246.0 and spread <= 12.0:
                return "white"
            if avg <= 10.0 and spread <= 12.0:
                return "black"
            return None

        left = 0
        while left < w // 2 and _is_solid_col(left) is not None:
            left += 1
        right = 0
        while right < w // 2 and _is_solid_col(w - 1 - right) is not None:
            right += 1
        top = 0
        while top < h // 2 and _is_solid_row(top) is not None:
            top += 1
        bottom = 0
        while bottom < h // 2 and _is_solid_row(h - 1 - bottom) is not None:
            bottom += 1

        max_side_w = int(w * max_margin_ratio)
        max_side_h = int(h * max_margin_ratio)
        if left > max_side_w or right > max_side_w:
            return f"豆包成图左右出现纯色留边（左 {left}px / 右 {right}px），非满画幅输出，建议使用免费精准排版或重试"
        if top > max_side_h or bottom > max_side_h:
            return f"豆包成图上下出现纯色留边（上 {top}px / 下 {bottom}px），非满画幅输出，建议使用免费精准排版或重试"
    return ""


# ---------------------------------------------------------------------------
# Account-Isolated Task Storage & Generation Orchestrator
# ---------------------------------------------------------------------------

def _safe_segment(value: object, fallback: str = "default") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(value or "").strip()).strip("._-")
    return cleaned or fallback


def selling_points_root(output_root: Path) -> Path:
    return Path(output_root).expanduser() / "selling_points"


def user_selling_points_dir(output_root: Path, user_id: str | int | None) -> Path:
    seg = _safe_segment(f"user_{user_id}" if user_id is not None else "local", "local")
    return selling_points_root(output_root) / seg


def _save_source_image_from_data_url(data_url: str, target_dir: Path, filename_hint: str = "source.jpg") -> tuple[Path, tuple[int, int]]:
    raw_text = str(data_url or "").strip()
    if "," in raw_text and raw_text.startswith("data:"):
        _, b64_part = raw_text.split(",", 1)
    else:
        b64_part = raw_text
    try:
        image_bytes = base64.b64decode(b64_part, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("上传图片解码失败，请重新选择图片") from exc
    if not image_bytes:
        raise ValueError("请先上传原素材图片")
    if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
        raise ValueError("原图文件不能超过 15 MB")
    try:
        with Image.open(BytesIO(image_bytes)) as im:
            im.load()
            size = im.size
            rgb = im.convert("RGB")
            target_dir.mkdir(parents=True, exist_ok=True)
            out_path = target_dir / "source.jpg"
            rgb.save(out_path, format="JPEG", quality=95, optimize=True)
            return out_path, size
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法识别图片格式，请上传 JPG/PNG/WEBP 图片：{exc}") from exc


def generate_selling_point_task(
    *,
    output_root: Path,
    user: Mapping[str, Any] | None,
    source_image_data: str,
    source_filename: str,
    chinese_source: Mapping[str, Any],
    translations: Mapping[str, Mapping[str, Any]],
    languages: list[str],
    aspect_ratio: str,
    style_id: str,
    render_mode: str = "precise",
    auto_expand: bool = True,
    ark_api_key: str = "",
    ark_model: str = "",
    ark_endpoint: str = DEFAULT_ARK_IMAGE_ENDPOINT,
    billing_log_root: Path | None = None,
) -> dict[str, Any]:
    langs = normalize_language_codes(languages)
    ratio = normalize_aspect_ratio(aspect_ratio)
    style = normalize_style_id(style_id)
    mode = normalize_render_mode(render_mode)
    ratio_cfg = SELLING_POINT_ASPECT_RATIOS[ratio]
    style_name = STYLE_PRESETS_BY_ID[style]["name"]
    layout_side = str(STYLE_PRESETS_BY_ID.get(style, {}).get("layout_side") or "right")

    effective_model = str(ark_model or "").strip() or DEFAULT_ARK_IMAGE_MODEL
    if mode in {"ark", "hybrid"} and not str(ark_api_key or "").strip():
        raise ValueError("当前账号未配置豆包（Ark）API 密钥，请先在右上角「配置密钥」保存，或切换「免费排版」模式")

    now = datetime.now(timezone.utc)
    local_now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    task_id = f"sp-{now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    user_id = user.get("id") if isinstance(user, Mapping) else None
    username = str((user or {}).get("username") or "local").strip() or "local"
    display_name = str((user or {}).get("display_name") or username).strip() or username

    def _emit_ark_billing(
        *,
        lang_code: str,
        product_label: str,
        output_size: str,
        output_width: int | None = None,
        output_height: int | None = None,
        status: str,
        confirmed_images: int,
        risk_images: int,
        request_id: str = "",
        http_status: int | None = None,
        error: str = "",
    ) -> dict[str, Any]:
        fb_w, fb_h = _parse_size_dims(output_size)
        event = {
            "task_id": task_id,
            "created_at": local_now_iso,
            "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "owner_user_id": user_id,
            "owner_username": username,
            "provider": "ark",
            "model": effective_model,
            "render_mode": mode,
            "style_id": style,
            "style_name": style_name,
            "lang": lang_code,
            "aspect_ratio": ratio,
            "input_images": 1,
            "output_size": output_size,
            "output_width": output_width or fb_w,
            "output_height": output_height or fb_h,
            "request_id": str(request_id or ""),
            "status": status,
            "confirmed_images": max(int(confirmed_images), 0),
            "risk_images": max(int(risk_images), 0),
            "http_status": http_status,
            "error": str(error or ""),
            "product_name": product_label,
        }
        append_selling_point_billing_event(billing_log_root, event)
        return event

    task_dir = user_selling_points_dir(output_root, user_id) / task_id
    source_path, src_size = _save_source_image_from_data_url(source_image_data, task_dir, source_filename)

    hybrid_source_path = source_path
    hybrid_request_id = ""
    outpaint_billing: dict[str, Any] | None = None
    if mode == "hybrid":
        outpaint_path = task_dir / "expanded_source.jpg"
        outpaint_prompt = build_ark_outpaint_prompt(aspect_ratio=ratio, layout_side=layout_side)
        outpaint_cfg = ArkImageConfig(
            endpoint=ark_endpoint or DEFAULT_ARK_IMAGE_ENDPOINT,
            model=effective_model,
            api_key=ark_api_key.strip(),
            size=ratio_cfg["outpaint_size"],
        )
        ark_call_recorded = False
        try:
            outpaint_res = generate_ark_image(outpaint_cfg, outpaint_prompt, [source_path], outpaint_path)
            gen_w, gen_h = _parse_size_dims(ratio_cfg["outpaint_size"])
            try:
                with Image.open(outpaint_res.output_path) as generated:
                    gen_w, gen_h = generated.size
            except OSError:
                pass
            margin_err = detect_solid_margin_violation(outpaint_res.output_path)
            ark_call_recorded = True
            outpaint_billing = _emit_ark_billing(
                lang_code="outpaint",
                product_label=f"卖点图 · {style_name} · 扩图底图",
                output_size=ratio_cfg["outpaint_size"],
                output_width=gen_w,
                output_height=gen_h,
                status="confirmed",
                confirmed_images=max(int(getattr(outpaint_res, "generated_images", 1)), 1),
                risk_images=0,
                request_id=outpaint_res.request_id,
                error=margin_err or "",
            )
            if margin_err:
                outpaint_res.output_path.unlink(missing_ok=True)
                raise RuntimeError(margin_err)
            hybrid_source_path = outpaint_res.output_path
            hybrid_request_id = outpaint_res.request_id
        except ArkImageRequestError as exc:
            if not ark_call_recorded:
                _emit_ark_billing(
                    lang_code="outpaint",
                    product_label=f"卖点图 · {style_name} · 扩图底图",
                    output_size=ratio_cfg["outpaint_size"],
                    status="uncertain" if exc.uncertain_charge else "confirmed_no_charge",
                    confirmed_images=0,
                    risk_images=1 if exc.uncertain_charge else 0,
                    request_id=exc.request_id,
                    http_status=exc.status_code,
                    error=str(exc),
                )
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        except (ValueError, OSError, RuntimeError) as exc:
            if not ark_call_recorded and not isinstance(exc, ValueError):
                _emit_ark_billing(
                    lang_code="outpaint",
                    product_label=f"卖点图 · {style_name} · 扩图底图",
                    output_size=ratio_cfg["outpaint_size"],
                    status="uncertain",
                    confirmed_images=0,
                    risk_images=1,
                    error=str(exc),
                )
            shutil.rmtree(task_dir, ignore_errors=True)
            raise

    outputs: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for lang in langs:
        copy_data = translations.get(lang) if isinstance(translations.get(lang), Mapping) else {}
        if not str(copy_data.get("title") or "").strip() and not str(copy_data.get("subtitle") or "").strip() and not (copy_data.get("bullets") or []):
            errors.append({"lang": lang, "error": f"{SELLING_POINT_LANGUAGES[lang]['label']} 文案为空，请先翻译或填写"})
            continue

        out_name = f"result_{lang}_{style}_{ratio.replace(':', 'x')}.jpg"
        out_path = task_dir / out_name
        ark_call_recorded = False
        try:
            if mode == "ark":
                prompt = build_ark_infographic_prompt(
                    lang_code=lang,
                    copy_data=copy_data,
                    style_id=style,
                    aspect_ratio=ratio,
                )
                cfg = ArkImageConfig(
                    endpoint=ark_endpoint or DEFAULT_ARK_IMAGE_ENDPOINT,
                    model=effective_model,
                    api_key=ark_api_key.strip(),
                    size=ratio_cfg["ark_size"],
                )
                result = generate_ark_image(cfg, prompt, [source_path], out_path)
                gen_w, gen_h = _parse_size_dims(ratio_cfg["ark_size"])
                try:
                    with Image.open(result.output_path) as generated:
                        gen_w, gen_h = generated.size
                except OSError:
                    pass
                margin_err = detect_solid_margin_violation(result.output_path)
                ark_call_recorded = True
                billing_event = _emit_ark_billing(
                    lang_code=lang,
                    product_label=f"卖点图 · {style_name} · {lang.upper()}",
                    output_size=ratio_cfg["ark_size"],
                    output_width=gen_w,
                    output_height=gen_h,
                    status="confirmed",
                    confirmed_images=max(int(getattr(result, "generated_images", 1)), 1),
                    risk_images=0,
                    request_id=result.request_id,
                    error=margin_err or "",
                )
                if margin_err:
                    result.output_path.unlink(missing_ok=True)
                    raise RuntimeError(margin_err)
                outputs.append(
                    {
                        "lang": lang,
                        "lang_label": SELLING_POINT_LANGUAGES[lang]["label"],
                        "file": out_name,
                        "width": gen_w,
                        "height": gen_h,
                        "engine": "ark",
                        "model": effective_model,
                        "request_id": result.request_id,
                        "provider_billing": billing_event,
                        "copy": {
                            "title": str(copy_data.get("title") or "").strip(),
                            "subtitle": str(copy_data.get("subtitle") or "").strip(),
                            "bullets": [str(b).strip() for b in (copy_data.get("bullets") or []) if str(b).strip()],
                            "badge_size": str(copy_data.get("badge_size") or "").strip(),
                            "badge_highlight": str(copy_data.get("badge_highlight") or "").strip(),
                        },
                    }
                )
            else:
                saved = render_selling_point_precise(
                    source_path=hybrid_source_path if mode == "hybrid" else source_path,
                    output_path=out_path,
                    copy_data=copy_data,
                    style_id=style,
                    aspect_ratio=ratio,
                    auto_expand=False if mode == "hybrid" else bool(auto_expand),
                    lang_code=lang,
                )
                with Image.open(saved) as generated:
                    gen_w, gen_h = generated.size
                outputs.append(
                    {
                        "lang": lang,
                        "lang_label": SELLING_POINT_LANGUAGES[lang]["label"],
                        "file": out_name,
                        "width": gen_w,
                        "height": gen_h,
                        "engine": mode,
                        "model": f"{effective_model}+precise" if mode == "hybrid" else "precise-layout-v2",
                        "request_id": hybrid_request_id if mode == "hybrid" else "",
                        "copy": {
                            "title": str(copy_data.get("title") or "").strip(),
                            "subtitle": str(copy_data.get("subtitle") or "").strip(),
                            "bullets": [str(b).strip() for b in (copy_data.get("bullets") or []) if str(b).strip()],
                            "badge_size": str(copy_data.get("badge_size") or "").strip(),
                            "badge_highlight": str(copy_data.get("badge_highlight") or "").strip(),
                        },
                    }
                )
        except ArkImageRequestError as exc:
            if mode == "ark" and not ark_call_recorded:
                _emit_ark_billing(
                    lang_code=lang,
                    product_label=f"卖点图 · {style_name} · {lang.upper()}",
                    output_size=ratio_cfg["ark_size"],
                    status="uncertain" if exc.uncertain_charge else "confirmed_no_charge",
                    confirmed_images=0,
                    risk_images=1 if exc.uncertain_charge else 0,
                    request_id=exc.request_id,
                    http_status=exc.status_code,
                    error=str(exc),
                )
            errors.append({"lang": lang, "error": str(exc)})
        except (ValueError, OSError, RuntimeError) as exc:
            if mode == "ark" and not ark_call_recorded and not isinstance(exc, ValueError):
                _emit_ark_billing(
                    lang_code=lang,
                    product_label=f"卖点图 · {style_name} · {lang.upper()}",
                    output_size=ratio_cfg["ark_size"],
                    status="uncertain",
                    confirmed_images=0,
                    risk_images=1,
                    error=str(exc),
                )
            errors.append({"lang": lang, "error": str(exc)})

    if not outputs and errors:
        shutil.rmtree(task_dir, ignore_errors=True)
        raise RuntimeError("；".join(f"{e['lang'].upper()}: {e['error']}" for e in errors))

    record = {
        "task_id": task_id,
        "created_at": now.isoformat(),
        "owner_user_id": user_id,
        "owner_username": username,
        "owner_display_name": display_name,
        "source_filename": str(source_filename or "source.jpg").strip() or "source.jpg",
        "source_file": "source.jpg",
        "source_width": src_size[0],
        "source_height": src_size[1],
        "aspect_ratio": ratio,
        "style_id": style,
        "style_name": style_name,
        "render_mode": mode,
        "model": effective_model if mode == "ark" else (f"{effective_model}+precise" if mode == "hybrid" else "precise-layout-v2"),
        "languages": langs,
        "chinese_source": {
            "title": str(chinese_source.get("title") or "").strip(),
            "subtitle": str(chinese_source.get("subtitle") or "").strip(),
            "bullets": [str(b).strip() for b in (chinese_source.get("bullets") or []) if str(b).strip()],
        },
        "translations": {k: dict(v) for k, v in translations.items() if k in SELLING_POINT_LANGUAGES},
        "outputs": outputs,
        "errors": errors,
        **({"outpaint_billing": outpaint_billing} if outpaint_billing is not None else {}),
    }
    meta_path = task_dir / "task.json"
    meta_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def list_selling_point_tasks(
    output_root: Path,
    *,
    user: Mapping[str, Any] | None,
    is_admin: bool = False,
    limit: int = 30,
) -> list[dict[str, Any]]:
    base = selling_points_root(output_root)
    if not base.is_dir():
        return []
    if is_admin:
        search_dirs = [d for d in base.iterdir() if d.is_dir()]
    else:
        user_dir = user_selling_points_dir(output_root, user.get("id") if isinstance(user, Mapping) else None)
        search_dirs = [user_dir] if user_dir.is_dir() else []

    records: list[dict[str, Any]] = []
    for owner_dir in search_dirs:
        for task_dir in owner_dir.iterdir():
            meta_path = task_dir / "task.json"
            if not meta_path.is_file():
                continue
            try:
                rec = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(rec, dict) and rec.get("task_id"):
                    records.append(rec)
            except Exception:  # noqa: BLE001
                continue
    records.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return records[:limit]


def resolve_selling_point_task_dir(
    output_root: Path,
    *,
    task_id: str,
    user: Mapping[str, Any] | None,
    is_admin: bool = False,
) -> tuple[Path, dict[str, Any]] | None:
    safe_task_id = _safe_segment(task_id, "")
    if not safe_task_id or safe_task_id != str(task_id or "").strip():
        return None
    base = selling_points_root(output_root)
    if not base.is_dir():
        return None
    if is_admin:
        candidates = [d / safe_task_id for d in base.iterdir() if d.is_dir()]
    else:
        candidates = [user_selling_points_dir(output_root, user.get("id") if isinstance(user, Mapping) else None) / safe_task_id]

    for task_dir in candidates:
        meta_path = task_dir / "task.json"
        if meta_path.is_file():
            try:
                rec = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(rec, dict):
                    return task_dir, rec
            except Exception:  # noqa: BLE001
                return None
    return None


def resolve_selling_point_file(
    output_root: Path,
    *,
    task_id: str,
    filename: str,
    user: Mapping[str, Any] | None,
    is_admin: bool = False,
) -> Path | None:
    found = resolve_selling_point_task_dir(output_root, task_id=task_id, user=user, is_admin=is_admin)
    if found is None:
        return None
    task_dir, _ = found
    clean_name = Path(str(filename or "")).name
    if not clean_name or clean_name != str(filename or "").strip():
        return None
    target = (task_dir / clean_name).resolve()
    try:
        target.relative_to(task_dir.resolve())
    except ValueError:
        return None
    return target if target.is_file() else None


def build_selling_point_zip_bytes(
    output_root: Path,
    *,
    task_id: str,
    user: Mapping[str, Any] | None,
    is_admin: bool = False,
) -> tuple[str, bytes] | None:
    found = resolve_selling_point_task_dir(output_root, task_id=task_id, user=user, is_admin=is_admin)
    if found is None:
        return None
    task_dir, rec = found
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in rec.get("outputs") or []:
            fname = Path(str(item.get("file") or "")).name
            fpath = task_dir / fname
            if fpath.is_file():
                zf.write(fpath, arcname=fname)
    zip_name = f"{rec.get('task_id', 'selling-points')}.zip"
    return zip_name, buf.getvalue()


def delete_selling_point_task(
    output_root: Path,
    *,
    task_id: str,
    user: Mapping[str, Any] | None,
    is_admin: bool = False,
) -> bool:
    found = resolve_selling_point_task_dir(output_root, task_id=task_id, user=user, is_admin=is_admin)
    if found is None:
        return False
    task_dir, _ = found
    shutil.rmtree(task_dir, ignore_errors=True)
    return True
