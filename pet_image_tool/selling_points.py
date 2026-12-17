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
from typing import Any, Mapping
from urllib import error as urlerror, request as urlrequest
import uuid
import zipfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .ark_image import ArkImageConfig, ArkImageRequestError, generate_ark_image


DEFAULT_DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_ARK_CHAT_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
DEFAULT_ARK_CHAT_MODEL = "doubao-seed-2-0-lite-260428"
DEFAULT_ARK_IMAGE_ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
DEFAULT_ARK_IMAGE_MODEL = "doubao-seedream-5-5-261028"
MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB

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
        "ark_size": "1728x2304",
        "precise_size": (1200, 1600),
    },
    "1:1": {
        "ratio": "1:1",
        "label": "1:1 方图",
        "hint": "通用主图",
        "ark_size": "2048x2048",
        "precise_size": (1600, 1600),
    },
    "4:3": {
        "ratio": "4:3",
        "label": "4:3 横图",
        "hint": "横版展示",
        "ark_size": "2304x1728",
        "precise_size": (1600, 1200),
    },
}

SELLING_POINT_STYLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "editorial",
        "name": "大气端庄",
        "subtitle": "品牌画报 · 暖米金调",
        "description": "居中品牌感主标题 + 底部三栏结构化卖点条，稳重耐看，适合高客单主推款。",
        "swatches": ["#F5EEE4", "#2A1C13", "#B08656"],
        "ai_direction": (
            "Brand Editorial Lookbook aesthetic: refined warm ivory/cream soft gradient veil at the top and bottom, "
            "elegant high-contrast dark espresso serif main headline centered at top with a thin champagne-gold divider "
            "and tracked-out uppercase subtitle below it; at the bottom center, a clean warm frosted-ivory horizontal "
            "panel with a delicate champagne-gold hairline border dividing the selling points evenly into neat columns. "
            "Refined, dignified, magazine-grade luxury pet fashion look."
        ),
    },
    {
        "id": "quiet_luxury",
        "name": "高端冷静",
        "subtitle": "静奢极简 · 深炭磨砂",
        "description": "低饱和冷灰/深炭半透明磨砂玻璃条 + 极简无衬线排版与序号点缀，高级克制。",
        "swatches": ["#181A1E", "#F8F8F6", "#D6BA92"],
        "ai_direction": (
            "Quiet Luxury Minimalist aesthetic: subtle dark charcoal vignette at the very top and bottom edges, "
            "crisp clean geometric sans-serif white headline centered at top with restrained subtitle flanked by em-dashes; "
            "at the bottom center, sleek dark smoky frosted-glass rounded strips with ultra-thin white translucent borders, "
            "subtle warm-champagne accent dots and right-aligned minimalist numbering (01, 02, 03). "
            "Calm, architectural, high-end European editorial feel."
        ),
    },
    {
        "id": "ozon_card",
        "name": "Ozon 高转化卡片",
        "subtitle": "爆款信息流 · 手机端清晰",
        "description": "顶部深色胶囊副标 + 醒目大主标 + 底部高对比度圆角磨砂卖点胶囊与极简图标。",
        "swatches": ["#FFFDF9", "#302218", "#D6B48A"],
        "ai_direction": (
            "High-converting Ozon e-commerce infographic aesthetic (mobile-first readability): "
            "at the top center, a compact dark espresso rounded pill badge for the subtitle above a bold, crystal-clear "
            "sans-serif main headline; at the bottom center, clean frosted warm-white rounded pill badges with crisp "
            "minimalist monochrome line icons (such as cotton/fleece, dog & cat silhouette, snowflake/shield) and bold "
            "easy-to-read selling-point text. High contrast, scannable even as a small mobile thumbnail, zero clutter."
        ),
    },
    {
        "id": "detail_focus",
        "name": "质感细节标注",
        "subtitle": "面料痛点 · 精致徽章",
        "description": "突出面料、保暖与实用功能标签，用紧凑特性徽章与干净留白打消网购顾虑。",
        "swatches": ["#F3F4F6", "#1F2937", "#4B5563"],
        "ai_direction": (
            "Fabric & Craftsmanship Feature-Focus aesthetic: clean studio-grade typography with a crisp architectural "
            "title lockup at the top center, paired with structured translucent pearl-white feature cards at the bottom "
            "featuring subtle thin dark-slate accent bars and minimal technical icons highlighting material softness, "
            "fit, and cold-weather performance. Clean, trustworthy, zero cheap promotional stickers."
        ),
    },
    {
        "id": "warm_lifestyle",
        "name": "温暖生活感",
        "subtitle": "清爽萌宠 · 奶油柔和",
        "description": "奶油白与浅燕麦柔和卡片，圆角亲和排版，兼顾宠物主情感共鸣与清爽高级感。",
        "swatches": ["#FAF5EE", "#5C4033", "#D8A47F"],
        "ai_direction": (
            "Warm Cozy Pet Lifestyle aesthetic: soft creamy oat & warm cocoa palette, gentle rounded typography at "
            "the top center, and soft milk-frosted rounded cards with warm caramel icon circles at the bottom center. "
            "Inviting, cozy, Pinterest-style modern pet brand look—clean and never cluttered or garish."
        ),
    },
]

STYLE_PRESETS_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in SELLING_POINT_STYLE_PRESETS}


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
    value = str(raw or "ozon_card").strip().lower()
    return value if value in STYLE_PRESETS_BY_ID else "ozon_card"


def normalize_render_mode(raw: Any) -> str:
    value = str(raw or "ark").strip().lower()
    return value if value in {"ark", "precise"} else "ark"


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
    style = STYLE_PRESETS_BY_ID.get(normalize_style_id(style_id), SELLING_POINT_STYLE_PRESETS[2])
    lang_meta = SELLING_POINT_LANGUAGES.get(lang_code, SELLING_POINT_LANGUAGES["ru"])
    title = str(copy_data.get("title") or "").strip()
    subtitle = str(copy_data.get("subtitle") or "").strip()
    bullets = [str(item).strip() for item in (copy_data.get("bullets") or []) if str(item).strip()][:5]

    text_lines: list[str] = []
    if title:
        text_lines.append(f'- Top Main Headline (uppercase, bold, centered): "{title}"')
    if subtitle:
        text_lines.append(f'- Top Subtitle / Tag (centered near headline): "{subtitle}"')
    for idx, bullet in enumerate(bullets, start=1):
        text_lines.append(f'- Selling Point Badge {idx}: "{bullet}"')

    text_block = "\n".join(text_lines) if text_lines else "- Keep clean minimal e-commerce framing."

    return (
        f"Create a high-converting Ozon e-commerce product selling-point infographic ({aspect_ratio} aspect ratio) "
        f"in {lang_meta['native']} based strictly on the provided reference product photo.\n\n"
        "STRICT SUBJECT LOCK (HIGHEST PRIORITY):\n"
        "1. Keep the EXACT pet model (breed, face, eyes, fur color, fur texture, pose, expression) and the EXACT "
        "garment/clothing (pattern, fabric texture, colors, buttons, trim, decorative details, fit) 100% identical to "
        "the reference photo. Do NOT redraw, alter, recolor, or distort the pet or the clothing.\n"
        "2. If the target aspect ratio differs from the reference photo, keep the pet and clothing intact in the center "
        "and naturally extend only the soft studio/room background edges.\n"
        "3. Never cover the pet's face, ears, or main garment area with text or badges.\n\n"
        "OZON SAFE ZONES & MOBILE READABILITY:\n"
        "- Leave all four corners completely clear of text and icons (avoiding Ozon corner badges/discount stickers).\n"
        "- Place the title block cleanly in the upper-center safe area and the selling-point cards cleanly in the "
        "lower-center safe area.\n"
        "- Typography must be razor-sharp, high-contrast, properly kerned, and easily readable on a smartphone thumbnail.\n\n"
        f"VISUAL STYLE DIRECTION ({style['name']}):\n"
        f"{style['ai_direction']}\n\n"
        f"EXACT VERBATIM {lang_meta['native'].upper()} TEXT TO RENDER (spell every character accurately, including "
        "all Cyrillic letters or Spanish accents; do NOT add any extra unrequested words, prices, watermarks, or gibberish):\n"
        f"{text_block}"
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


def _prepare_canvas(source_path: Path, target_size: tuple[int, int]) -> Image.Image:
    w, h = target_size
    with Image.open(source_path) as raw:
        im = raw.convert("RGB")
        src_w, src_h = im.size
        src_ratio = src_w / max(1, src_h)
        dst_ratio = w / max(1, h)
        if abs(src_ratio - dst_ratio) < 0.08:
            # Close ratio: gentle center crop without distorting subject
            if src_ratio > dst_ratio:
                new_w = int(round(src_h * dst_ratio))
                left = max(0, (src_w - new_w) // 2)
                cropped = im.crop((left, 0, left + new_w, src_h))
            else:
                new_h = int(round(src_w / dst_ratio))
                top = max(0, (src_h - new_h) // 2)
                cropped = im.crop((0, top, src_w, top + new_h))
            return cropped.resize((w, h), Image.Resampling.LANCZOS).convert("RGBA")

        # Larger ratio difference: blurred ambient studio fill + intact full subject in center
        bg = im.resize((w, h), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(42)).convert("RGBA")
        # Soft light veil on extended edges
        veil = Image.new("RGBA", (w, h), (246, 242, 236, 52))
        bg = Image.alpha_composite(bg, veil)
        scale = min(w / src_w, h / src_h)
        fg_w = max(1, int(round(src_w * scale)))
        fg_h = max(1, int(round(src_h * scale)))
        fg = im.resize((fg_w, fg_h), Image.Resampling.LANCZOS).convert("RGBA")
        bg.paste(fg, ((w - fg_w) // 2, (h - fg_h) // 2))
        return bg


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


def _draw_centered(draw: ImageDraw.ImageDraw, width: int, y: int, text: str, font, fill) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text(((width - tw) / 2, y), text, font=font, fill=fill)
    return bbox[3] - bbox[1]


def _draw_minimal_icon(draw: ImageDraw.ImageDraw, idx: int, cx: int, cy: int, r: int, color: tuple[int, int, int, int]) -> None:
    kind = idx % 3
    if kind == 0:
        # Softness / cloud
        draw.ellipse([cx - r, cy - r * 0.45, cx, cy + r * 0.45], outline=color, width=3)
        draw.ellipse([cx - r * 0.45, cy - r * 0.8, cx + r * 0.45, cy + r * 0.1], outline=color, width=3)
        draw.ellipse([cx, cy - r * 0.45, cx + r, cy + r * 0.45], outline=color, width=3)
    elif kind == 1:
        # Paw
        draw.ellipse([cx - r * 0.42, cy - r * 0.05, cx + r * 0.42, cy + r * 0.65], fill=color)
        for dx, dy in [(-0.55, -0.35), (-0.18, -0.65), (0.18, -0.65), (0.55, -0.35)]:
            draw.ellipse([cx + dx * r - 4, cy + dy * r - 4, cx + dx * r + 4, cy + dy * r + 4], fill=color)
    else:
        # Snowflake / protection
        for dx, dy in [(1, 0), (0, 1), (0.7, 0.7), (0.7, -0.7)]:
            draw.line([cx - dx * r, cy - dy * r, cx + dx * r, cy + dy * r], fill=color, width=3)
        draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=color)


def render_selling_point_precise(
    *,
    source_path: Path,
    output_path: Path,
    copy_data: Mapping[str, Any],
    style_id: str,
    aspect_ratio: str,
) -> Path:
    ratio_cfg = SELLING_POINT_ASPECT_RATIOS[normalize_aspect_ratio(aspect_ratio)]
    w, h = ratio_cfg["precise_size"]
    style = normalize_style_id(style_id)
    img = _prepare_canvas(source_path, (w, h))

    title = str(copy_data.get("title") or "").strip().upper()
    subtitle = str(copy_data.get("subtitle") or "").strip().upper()
    bullets = [str(item).strip() for item in (copy_data.get("bullets") or []) if str(item).strip()][:4]

    scale = min(w, h) / 1200.0
    pad_x = int(round(w * 0.075))
    safe_w = w - pad_x * 2

    if style == "editorial":
        img = _add_gradient(img, 0, int(h * 0.22), (245, 238, 228), 220, 0)
        img = _add_gradient(img, int(h * 0.72), h, (34, 24, 18), 0, 220)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.032)
        if title:
            f_title = _fit_font(draw, _SERIF_BOLD_CANDIDATES, title, int(safe_w * 0.94), int(60 * scale))
            th = _draw_centered(draw, w, y_cursor, title, f_title, (42, 28, 19, 255))
            y_cursor += th + int(14 * scale)
        if subtitle:
            draw.line([(w // 2 - int(120 * scale), y_cursor), (w // 2 + int(120 * scale), y_cursor)], fill=(176, 134, 86, 225), width=2)
            y_cursor += int(12 * scale)
            f_sub = _fit_font(draw, _SANS_BOLD_CANDIDATES, subtitle, int(safe_w * 0.85), int(26 * scale))
            _draw_centered(draw, w, y_cursor, subtitle, f_sub, (95, 68, 46, 245))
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
                f_b = _fit_font(draw, _SANS_BOLD_CANDIDATES, item, int(col_w - 28 * scale), int(27 * scale), min_size=16)
                bb = draw.textbbox((0, 0), item, font=f_b)
                draw.text((cx - (bb[2] - bb[0]) / 2, y0 + (panel_h - (bb[3] - bb[1])) / 2 - 2), item, font=f_b, fill=(42, 28, 19, 255))

    elif style == "quiet_luxury":
        img = _add_gradient(img, 0, int(h * 0.20), (20, 22, 26), 185, 0)
        img = _add_gradient(img, int(h * 0.72), h, (16, 18, 22), 0, 220)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.036)
        if title:
            f_title = _fit_font(draw, _SANS_BOLD_CANDIDATES, title, int(safe_w * 0.94), int(56 * scale))
            th = _draw_centered(draw, w, y_cursor, title, f_title, (248, 248, 246, 255))
            y_cursor += th + int(14 * scale)
        if subtitle:
            sub_txt = f"—  {subtitle}  —"
            f_sub = _fit_font(draw, _SANS_REG_CANDIDATES, sub_txt, int(safe_w * 0.85), int(25 * scale))
            _draw_centered(draw, w, y_cursor, sub_txt, f_sub, (226, 224, 218, 235))
        if bullets:
            row_h = int(64 * scale)
            gap = int(14 * scale)
            total_h = len(bullets) * row_h + max(0, len(bullets) - 1) * gap
            y = h - int(h * 0.045) - total_h
            for idx, item in enumerate(bullets):
                box = (pad_x + int(20 * scale), y, w - pad_x - int(20 * scale), y + row_h)
                img = _draw_frosted_box(img, box, int(12 * scale), (22, 24, 28, 155), (255, 255, 255, 95), 1, 22)
                draw = ImageDraw.Draw(img)
                draw.ellipse([box[0] + int(26 * scale), y + row_h // 2 - 5, box[0] + int(26 * scale) + 10, y + row_h // 2 + 5], fill=(214, 186, 146, 255))
                f_b = _fit_font(draw, _SANS_REG_CANDIDATES, item, int(box[2] - box[0] - 140 * scale), int(26 * scale), min_size=17)
                bb = draw.textbbox((0, 0), item, font=f_b)
                draw.text((box[0] + int(56 * scale), y + (row_h - (bb[3] - bb[1])) / 2 - 2), item, font=f_b, fill=(248, 248, 246, 255))
                num = f"0{idx + 1}"
                f_num = _load_font(_SANS_REG_CANDIDATES, int(22 * scale))
                nb = draw.textbbox((0, 0), num, font=f_num)
                draw.text((box[2] - int(32 * scale) - (nb[2] - nb[0]), y + (row_h - (nb[3] - nb[1])) / 2 - 1), num, font=f_num, fill=(214, 186, 146, 215))
                y += row_h + gap

    elif style == "detail_focus":
        img = _add_gradient(img, 0, int(h * 0.19), (243, 244, 246), 210, 0)
        img = _add_gradient(img, int(h * 0.72), h, (17, 24, 39), 0, 195)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.032)
        if title:
            f_title = _fit_font(draw, _SANS_BOLD_CANDIDATES, title, int(safe_w * 0.94), int(58 * scale))
            th = _draw_centered(draw, w, y_cursor, title, f_title, (17, 24, 39, 255))
            y_cursor += th + int(10 * scale)
        if subtitle:
            f_sub = _fit_font(draw, _SANS_REG_CANDIDATES, subtitle, int(safe_w * 0.85), int(25 * scale))
            _draw_centered(draw, w, y_cursor, subtitle, f_sub, (75, 85, 99, 245))
        if bullets:
            row_h = int(68 * scale)
            gap = int(14 * scale)
            total_h = len(bullets) * row_h + max(0, len(bullets) - 1) * gap
            y = h - int(h * 0.045) - total_h
            for idx, item in enumerate(bullets):
                box = (pad_x, y, w - pad_x, y + row_h)
                img = _draw_frosted_box(img, box, int(14 * scale), (255, 255, 255, 228), (209, 213, 219, 210), 2, 16)
                draw = ImageDraw.Draw(img)
                draw.rounded_rectangle([box[0] + int(16 * scale), y + int(14 * scale), box[0] + int(22 * scale), y + row_h - int(14 * scale)], radius=3, fill=(31, 41, 55, 255))
                f_b = _fit_font(draw, _SANS_BOLD_CANDIDATES, item, int(box[2] - box[0] - 80 * scale), int(27 * scale), min_size=17)
                bb = draw.textbbox((0, 0), item, font=f_b)
                draw.text((box[0] + int(42 * scale), y + (row_h - (bb[3] - bb[1])) / 2 - 2), item, font=f_b, fill=(17, 24, 39, 255))
                y += row_h + gap

    elif style == "warm_lifestyle":
        img = _add_gradient(img, 0, int(h * 0.20), (250, 245, 238), 215, 0)
        img = _add_gradient(img, int(h * 0.72), h, (92, 64, 51), 0, 175)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.032)
        if subtitle:
            f_badge = _fit_font(draw, _SANS_BOLD_CANDIDATES, subtitle, int(safe_w * 0.68), int(24 * scale))
            bb = draw.textbbox((0, 0), subtitle, font=f_badge)
            bw = (bb[2] - bb[0]) + int(56 * scale)
            bh = int(46 * scale)
            img = _draw_frosted_box(img, (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh), bh // 2, (216, 164, 127, 230), (255, 255, 255, 130), 1, 10)
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + int((bh - (bb[3] - bb[1])) / 2) - 2, subtitle, f_badge, (255, 252, 248, 255))
            y_cursor += bh + int(14 * scale)
        if title:
            f_title = _fit_font(draw, _SANS_BOLD_CANDIDATES, title, int(safe_w * 0.94), int(58 * scale))
            _draw_centered(draw, w, y_cursor, title, f_title, (74, 48, 36, 255))
        if bullets:
            row_h = int(72 * scale)
            gap = int(14 * scale)
            total_h = len(bullets) * row_h + max(0, len(bullets) - 1) * gap
            y = h - int(h * 0.045) - total_h
            for idx, item in enumerate(bullets):
                box = (pad_x, y, w - pad_x, y + row_h)
                img = _draw_frosted_box(img, box, row_h // 2, (255, 251, 245, 235), (216, 164, 127, 180), 2, 16)
                draw = ImageDraw.Draw(img)
                cr = int(24 * scale)
                cx = box[0] + int(14 * scale) + cr
                cy = y + row_h // 2
                draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=(216, 164, 127, 245))
                _draw_minimal_icon(draw, idx, cx, cy, int(12 * scale), (255, 252, 248, 255))
                f_b = _fit_font(draw, _SANS_BOLD_CANDIDATES, item, int(box[2] - (cx + cr + 34 * scale)), int(27 * scale), min_size=17)
                bb = draw.textbbox((0, 0), item, font=f_b)
                draw.text((cx + cr + int(20 * scale), y + (row_h - (bb[3] - bb[1])) / 2 - 2), item, font=f_b, fill=(74, 48, 36, 255))
                y += row_h + gap

    else:
        # ozon_card (default high-converting Ozon info-card)
        img = _add_gradient(img, 0, int(h * 0.20), (255, 252, 247), 205, 0)
        img = _add_gradient(img, int(h * 0.72), h, (28, 22, 18), 0, 185)
        draw = ImageDraw.Draw(img)
        y_cursor = int(h * 0.030)
        if subtitle:
            f_badge = _fit_font(draw, _SANS_BOLD_CANDIDATES, subtitle, int(safe_w * 0.72), int(24 * scale))
            bb = draw.textbbox((0, 0), subtitle, font=f_badge)
            bw = (bb[2] - bb[0]) + int(64 * scale)
            bh = int(48 * scale)
            img = _draw_frosted_box(img, (int((w - bw) / 2), y_cursor, int((w + bw) / 2), y_cursor + bh), bh // 2, (44, 32, 24, 232), (255, 255, 255, 95), 1, 12)
            draw = ImageDraw.Draw(img)
            _draw_centered(draw, w, y_cursor + int((bh - (bb[3] - bb[1])) / 2) - 2, subtitle, f_badge, (255, 244, 228, 255))
            y_cursor += bh + int(14 * scale)
        if title:
            f_title = _fit_font(draw, _SANS_BOLD_CANDIDATES, title, int(safe_w * 0.94), int(60 * scale))
            _draw_centered(draw, w, y_cursor, title, f_title, (38, 26, 18, 255))
        if bullets:
            row_h = int(74 * scale)
            gap = int(14 * scale)
            total_h = len(bullets) * row_h + max(0, len(bullets) - 1) * gap
            y = h - int(h * 0.045) - total_h
            for idx, item in enumerate(bullets):
                box = (pad_x, y, w - pad_x, y + row_h)
                img = _draw_frosted_box(img, box, row_h // 2, (255, 253, 249, 235), (214, 180, 138, 185), 2, 16)
                draw = ImageDraw.Draw(img)
                cr = int(25 * scale)
                cx = box[0] + int(14 * scale) + cr
                cy = y + row_h // 2
                draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=(48, 34, 24, 245))
                _draw_minimal_icon(draw, idx, cx, cy, int(12 * scale), (245, 224, 192, 255))
                f_b = _fit_font(draw, _SANS_BOLD_CANDIDATES, item, int(box[2] - (cx + cr + 34 * scale)), int(28 * scale), min_size=17)
                bb = draw.textbbox((0, 0), item, font=f_b)
                draw.text((cx + cr + int(22 * scale), y + (row_h - (bb[3] - bb[1])) / 2 - 2), item, font=f_b, fill=(38, 26, 18, 255))
                y += row_h + gap

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(output_path, format="JPEG", quality=94, optimize=True)
    return output_path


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
    render_mode: str = "ark",
    ark_api_key: str = "",
    ark_model: str = "",
    ark_endpoint: str = DEFAULT_ARK_IMAGE_ENDPOINT,
) -> dict[str, Any]:
    langs = normalize_language_codes(languages)
    ratio = normalize_aspect_ratio(aspect_ratio)
    style = normalize_style_id(style_id)
    mode = normalize_render_mode(render_mode)
    ratio_cfg = SELLING_POINT_ASPECT_RATIOS[ratio]

    effective_model = str(ark_model or "").strip() or DEFAULT_ARK_IMAGE_MODEL
    if mode == "ark" and not str(ark_api_key or "").strip():
        raise ValueError("当前账号未配置豆包（Ark）API 密钥，请先在右上角「配置密钥」保存，或切换「零改动精准排版」模式")

    now = datetime.now(timezone.utc)
    task_id = f"sp-{now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    user_id = user.get("id") if isinstance(user, Mapping) else None
    username = str((user or {}).get("username") or "local").strip() or "local"
    display_name = str((user or {}).get("display_name") or username).strip() or username

    task_dir = user_selling_points_dir(output_root, user_id) / task_id
    source_path, src_size = _save_source_image_from_data_url(source_image_data, task_dir, source_filename)

    outputs: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for lang in langs:
        copy_data = translations.get(lang) if isinstance(translations.get(lang), Mapping) else {}
        if not str(copy_data.get("title") or "").strip() and not str(copy_data.get("subtitle") or "").strip() and not (copy_data.get("bullets") or []):
            errors.append({"lang": lang, "error": f"{SELLING_POINT_LANGUAGES[lang]['label']} 文案为空，请先翻译或填写"})
            continue

        out_name = f"result_{lang}_{style}_{ratio.replace(':', 'x')}.jpg"
        out_path = task_dir / out_name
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
                with Image.open(result.output_path) as generated:
                    gen_w, gen_h = generated.size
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
                        "copy": {
                            "title": str(copy_data.get("title") or "").strip(),
                            "subtitle": str(copy_data.get("subtitle") or "").strip(),
                            "bullets": [str(b).strip() for b in (copy_data.get("bullets") or []) if str(b).strip()],
                        },
                    }
                )
            else:
                saved = render_selling_point_precise(
                    source_path=source_path,
                    output_path=out_path,
                    copy_data=copy_data,
                    style_id=style,
                    aspect_ratio=ratio,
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
                        "engine": "precise",
                        "model": "precise-layout-v1",
                        "request_id": "",
                        "copy": {
                            "title": str(copy_data.get("title") or "").strip(),
                            "subtitle": str(copy_data.get("subtitle") or "").strip(),
                            "bullets": [str(b).strip() for b in (copy_data.get("bullets") or []) if str(b).strip()],
                        },
                    }
                )
        except (ArkImageRequestError, ValueError, OSError, RuntimeError) as exc:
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
        "style_name": STYLE_PRESETS_BY_ID[style]["name"],
        "render_mode": mode,
        "model": effective_model if mode == "ark" else "precise-layout-v1",
        "languages": langs,
        "chinese_source": {
            "title": str(chinese_source.get("title") or "").strip(),
            "subtitle": str(chinese_source.get("subtitle") or "").strip(),
            "bullets": [str(b).strip() for b in (chinese_source.get("bullets") or []) if str(b).strip()],
        },
        "translations": {k: dict(v) for k, v in translations.items() if k in SELLING_POINT_LANGUAGES},
        "outputs": outputs,
        "errors": errors,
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
