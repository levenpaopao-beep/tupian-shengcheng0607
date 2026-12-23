from __future__ import annotations

import base64
import colorsys
from html import escape
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Mapping

from PIL import Image


ASSETS_FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"


def find_headless_browser() -> str:
    env_bin = os.environ.get("SP_CHROME_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        shutil.which("google-chrome") or "",
        shutil.which("microsoft-edge") or "",
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return ""


def _font_faces_css() -> str:
    defs = [
        ("SPMontserrat", "Montserrat-Bold.ttf", "100 900", "normal"),
        ("SPRubik", "Rubik-Variable.ttf", "300 900", "normal"),
        ("SPRubik", "Rubik-Italic.ttf", "300 900", "italic"),
        ("SPOswald", "Oswald-Variable.ttf", "200 700", "normal"),
        ("SPNunito", "Nunito-Variable.ttf", "200 900", "normal"),
    ]
    rules: list[str] = []
    for family, filename, weight, style in defs:
        p = ASSETS_FONTS_DIR / filename
        if p.is_file():
            rules.append(
                f"@font-face {{ font-family: '{family}'; src: url('{p.as_uri()}') format('truetype'); "
                f"font-weight: {weight}; font-style: {style}; }}"
            )
    return "\n".join(rules)


def _extract_garment_palette(source_path: Path) -> dict[str, str]:
    """Sample dominant garment hue from center-lower region to harmonize typography & accents."""
    try:
        with Image.open(source_path) as raw:
            im = raw.convert("RGB").resize((120, 160), Image.Resampling.BILINEAR)
        px = im.load()
        candidates: list[tuple[float, float, float]] = []
        for y in range(int(160 * 0.45), int(160 * 0.82)):
            for x in range(int(120 * 0.32), int(120 * 0.68)):
                r, g, b = px[x, y]
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                if s >= 0.16 and 0.18 <= v <= 0.94:
                    candidates.append((h, s, v))
        if not candidates:
            return {
                "dark": "#3A2648",
                "mid": "#5B3E6E",
                "soft": "#EFE8F4",
                "pill": "#F4D8C2",
                "brown": "#4E2F20",
            }
        # Histogram mode on circular hue (36 bins of 10 deg) weighted by saturation
        bins = [0.0] * 36
        for h, s, _ in candidates:
            idx = int(h * 36) % 36
            bins[idx] += s
        best_bin = max(range(36), key=lambda i: bins[i])
        avg_h = (best_bin + 0.5) / 36.0
        dr, dg, db = colorsys.hsv_to_rgb(avg_h, 0.46, 0.28)
        mr, mg, mb = colorsys.hsv_to_rgb(avg_h, 0.42, 0.42)
        sr, sg, sb = colorsys.hsv_to_rgb(avg_h, 0.16, 0.95)
        pr, pg, pb = colorsys.hsv_to_rgb(avg_h, 0.24, 0.93)
        return {
            "dark": f"#{int(dr*255):02x}{int(dg*255):02x}{int(db*255):02x}",
            "mid": f"#{int(mr*255):02x}{int(mg*255):02x}{int(mb*255):02x}",
            "soft": f"#{int(sr*255):02x}{int(sg*255):02x}{int(sb*255):02x}",
            "pill": f"#{int(pr*255):02x}{int(pg*255):02x}{int(pb*255):02x}",
            "brown": "#4E2F20",
        }
    except Exception:  # noqa: BLE001
        return {
            "dark": "#3A2648",
            "mid": "#5B3E6E",
            "soft": "#EFE8F4",
            "pill": "#F4D8C2",
            "brown": "#4E2F20",
        }


def _classify_icon(text: str, idx: int) -> str:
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


def _svg_icon(kind: str, color: str = "currentColor", size: int = 56) -> str:
    common = f'width="{size}" height="{size}" viewBox="0 0 64 64" fill="none" stroke="{escape(color)}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"'
    if kind == "temp":
        return f'<svg {common}><path d="M28 12a6 6 0 0 1 12 0v22.5a11 11 0 1 1-12 0V12z"/><circle cx="34" cy="44" r="5" fill="{escape(color)}" stroke="none"/><path d="M34 22v17M46 16h6M46 24h4M46 32h6"/></svg>'
    if kind == "ring":
        return f'<svg {common}><path d="M18 32a14 14 0 0 1 28 0v4H18v-4z"/><path d="M32 10v26"/><rect x="25" y="36" width="14" height="16" rx="4"/></svg>'
    if kind == "wind":
        return f'<svg {common}><path d="M10 22h32a6 6 0 1 0-6-6"/><path d="M10 34h40a6 6 0 1 1-6 6"/><path d="M10 46h22a5 5 0 1 1-5 5"/></svg>'
    if kind == "water":
        return f'<svg {common}><path d="M32 8S16 26 16 39a16 16 0 0 0 32 0C48 26 32 8 32 8z"/><path d="M24 41a8 8 0 0 0 8 8"/></svg>'
    if kind == "reflect":
        return f'<svg {common}><path d="M12 40h40"/><path d="M20 40a12 12 0 0 1 24 0"/><path d="M32 12v8M16 20l5 5M48 20l-5 5"/></svg>'
    if kind == "fit":
        return f'<svg {common}><path d="M22 12l10 8 10-8 10 10-6 10v20H18V32l-6-10 10-10z"/></svg>'
    if kind == "pet":
        return (
            f'<svg width="{size}" height="{size}" viewBox="0 0 64 64" fill="{escape(color)}">'
            '<ellipse cx="32" cy="41" rx="13" ry="11"/>'
            '<circle cx="17" cy="26" r="5"/><circle cx="27" cy="18" r="5"/>'
            '<circle cx="37" cy="18" r="5"/><circle cx="47" cy="26" r="5"/></svg>'
        )
    if kind == "fabric":
        return f'<svg {common}><path d="M18 44h28a10 10 0 0 0 2-19.8A13 13 0 0 0 22 22a11 11 0 0 0-4 22z"/></svg>'
    if kind == "heart":
        return (
            f'<svg width="{size}" height="{size}" viewBox="0 0 64 64" fill="{escape(color)}">'
            '<path d="M32 54S11 40 11 24a12 12 0 0 1 21-7.8A12 12 0 0 1 53 24c0 16-21 30-21 30z"/></svg>'
        )
    return f'<svg {common}><path d="M32 8v48M8 32h48M15 15l34 34M49 15L15 49"/></svg>'


def _image_to_data_url(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _fit_single_line_px(text: str, base_px: int, target_chars: int, min_px: int) -> int:
    n = max(1, len(text.strip()))
    if n <= target_chars:
        return base_px
    return max(min_px, int(round(base_px * (target_chars / n) ** 0.72)))


_SIZE_BADGE_LABELS: dict[str, dict[str, str]] = {
    "ru": {"colon": "РАЗМЕР:", "plural": "Размеры", "upper_plural": "РАЗМЕРЫ"},
    "en": {"colon": "SIZE:", "plural": "Sizes", "upper_plural": "SIZES"},
    "es": {"colon": "TALLA:", "plural": "Tallas", "upper_plural": "TALLAS"},
}


def size_badge_label(lang_code: str, variant: str = "plural") -> str:
    """Return localized size badge label for ru/en/es (defaults to ru)."""
    key = str(lang_code or "ru").strip().lower()
    table = _SIZE_BADGE_LABELS.get(key, _SIZE_BADGE_LABELS["ru"])
    return table.get(variant, table["plural"])


def build_selling_point_html(
    *,
    bg_data_url: str,
    width: int,
    height: int,
    style_id: str,
    copy_data: Mapping[str, Any],
    palette: Mapping[str, str] | None = None,
    lang_code: str = "ru",
) -> str:
    title = str(copy_data.get("title") or "").strip()
    subtitle = str(copy_data.get("subtitle") or "").strip()
    bullets = [str(item).strip() for item in (copy_data.get("bullets") or []) if str(item).strip()][:4]
    badge_size = str(copy_data.get("badge_size") or "").strip()
    badge_highlight = str(copy_data.get("badge_highlight") or "").strip()
    pal = palette or {"dark": "#3A2648", "mid": "#5B3E6E", "soft": "#EFE8F4", "pill": "#F4D8C2", "brown": "#4E2F20"}

    scale = min(width, height) / 1200.0
    fonts_css = _font_faces_css()

    base_css = f"""
    {fonts_css}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {width}px; height: {height}px; overflow: hidden;
      -webkit-font-smoothing: antialiased;
    }}
    .canvas {{
      position: relative;
      width: {width}px; height: {height}px;
      background-color: #f4f0ea;
      background-image: url('{bg_data_url}');
      background-size: 112% auto;
      background-position: 50% 88%;
      background-repeat: no-repeat;
      overflow: hidden;
    }}
    """

    if style_id == "ozon_right_clean":
        # Ref 1: Montserrat, clean single-line title, no thick white stroke, garment-harmonized dark plum
        title_px = _fit_single_line_px(title, int(68 * scale), 22, int(44 * scale))
        items_html = []
        for idx, text in enumerate(bullets[:3]):
            icon = _svg_icon(_classify_icon(text, idx), pal["dark"], int(68 * scale))
            sep = '<div class="rc-sep"></div>' if idx < len(bullets[:3]) - 1 else ""
            items_html.append(
                f'<div class="rc-item"><div class="rc-circle">{icon}</div>'
                f'<div class="rc-text">{escape(text)}</div></div>{sep}'
            )
        body = f"""
        <style>{base_css}
        .canvas {{ font-family: 'SPMontserrat', 'Helvetica Neue', sans-serif; }}
        .rc-veil {{
          position: absolute; inset: 0 0 auto 0; height: {int(height * 0.22)}px;
          background: linear-gradient(180deg, rgba(252,249,245,0.92) 0%, rgba(252,249,245,0.62) 55%, rgba(252,249,245,0) 100%);
        }}
        .rc-head {{
          position: absolute; top: {int(38 * scale)}px; left: {int(40 * scale)}px; right: {int(40 * scale)}px;
          text-align: center;
        }}
        .rc-title {{
          font-size: {title_px}px; font-weight: 800; line-height: 1.08;
          color: {pal["dark"]}; white-space: nowrap; letter-spacing: -0.02em;
        }}
        .rc-sub {{
          margin-top: {int(12 * scale)}px;
          font-size: {int(32 * scale)}px; font-weight: 600; color: {pal["mid"]};
        }}
        .rc-col {{
          position: absolute; right: {int(34 * scale)}px; top: {int(height * 0.24)}px; bottom: {int(height * 0.08)}px;
          width: {int(320 * scale)}px;
          display: flex; flex-direction: column; align-items: center; justify-content: space-between;
        }}
        .rc-item {{ display: flex; flex-direction: column; align-items: center; text-align: center; }}
        .rc-circle {{
          width: {int(132 * scale)}px; height: {int(132 * scale)}px; border-radius: 50%;
          background: rgba(255,255,255,0.96);
          box-shadow: 0 10px 26px rgba(30,20,40,0.14);
          display: flex; align-items: center; justify-content: center;
        }}
        .rc-text {{
          margin-top: {int(14 * scale)}px;
          font-size: {int(31 * scale)}px; font-weight: 700; line-height: 1.18;
          color: {pal["dark"]};
          text-shadow: 0 1px 14px rgba(255,255,255,0.95), 0 0 8px rgba(255,255,255,0.95);
        }}
        .rc-sep {{ width: {int(64 * scale)}px; height: 2px; background: {pal["mid"]}; opacity: 0.42; }}
        </style>
        <div class="canvas">
          <div class="rc-veil"></div>
          <div class="rc-head">
            {f'<div class="rc-title">{escape(title)}</div>' if title else ''}
            {f'<div class="rc-sub">{escape(subtitle)}</div>' if subtitle else ''}
          </div>
          <div class="rc-col">{''.join(items_html)}</div>
        </div>
        """

    elif style_id == "ozon_cream_cute":
        # Ref 5: Rubik Black chunky rounded headline + Nunito ExtraBold pill & circles + dashed size card
        title_px = _fit_single_line_px(title, int(134 * scale), 10, int(72 * scale))
        items_html = []
        for idx, text in enumerate(bullets[:3]):
            icon = _svg_icon(_classify_icon(text, idx), pal["dark"], int(76 * scale))
            items_html.append(
                f'<div class="cc-circle">{icon}<div class="cc-ctext">{escape(text.upper())}</div></div>'
            )
        size_html = (
            f'<div class="cc-size"><div class="cc-size-inner">'
            f'<div class="cc-size-lbl">{escape(size_badge_label(lang_code, "colon"))}</div>'
            f'<div class="cc-size-val">{escape(badge_size)}</div>'
            f'<div class="cc-paw">{_svg_icon("pet", pal["dark"], int(32 * scale))}</div>'
            f'</div></div>'
            if badge_size else ""
        )
        heart = _svg_icon("heart", "#E88B84", int(34 * scale))
        body = f"""
        <style>{base_css}
        .canvas {{ font-family: 'SPNunito', 'SPRubik', sans-serif; }}
        .cc-veil {{
          position: absolute; inset: 0 0 auto 0; height: {int(height * 0.25)}px;
          background: linear-gradient(180deg, rgba(253,248,242,0.92) 0%, rgba(253,248,242,0.52) 60%, rgba(253,248,242,0) 100%);
        }}
        .cc-head {{
          position: absolute; top: {int(22 * scale)}px; left: {int(30 * scale)}px; right: {int(30 * scale)}px;
          text-align: center; display: flex; flex-direction: column; align-items: center;
        }}
        .cc-title {{
          font-family: 'SPRubik', sans-serif;
          font-size: {title_px}px; font-weight: 900; line-height: 0.98;
          color: {pal["dark"]}; white-space: nowrap;
          -webkit-text-stroke: {int(16 * scale)}px #FFFFFF;
          paint-order: stroke fill;
          filter: drop-shadow(0 6px 14px rgba(40,25,20,0.20));
        }}
        .cc-sub-row {{
          margin-top: {int(14 * scale)}px; display: inline-flex; align-items: center; gap: {int(12 * scale)}px;
        }}
        .cc-sub-pill {{
          padding: {int(10 * scale)}px {int(34 * scale)}px; border-radius: 999px;
          background: {pal["pill"]}; border: 2px solid rgba(255,255,255,0.92);
          font-size: {int(36 * scale)}px; font-weight: 800; color: {pal["dark"]};
          box-shadow: 0 6px 16px rgba(40,25,20,0.12);
        }}
        .cc-col {{
          position: absolute; left: {int(30 * scale)}px; top: {int(height * 0.24)}px; bottom: {int(height * 0.065)}px;
          display: flex; flex-direction: column; justify-content: space-between;
        }}
        .cc-circle {{
          width: {int(246 * scale)}px; height: {int(246 * scale)}px; border-radius: 50%;
          background: rgba(255,253,250,0.96);
          border: 3px solid rgba(255,255,255,0.98);
          box-shadow: 0 12px 30px rgba(40,25,20,0.16);
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          padding: {int(18 * scale)}px; text-align: center;
        }}
        .cc-ctext {{
          margin-top: {int(10 * scale)}px;
          font-size: {int(26 * scale)}px; font-weight: 900; line-height: 1.15; color: {pal["dark"]};
        }}
        .cc-size {{
          position: absolute; right: {int(32 * scale)}px; top: {int(height * 0.265)}px;
          width: {int(306 * scale)}px; padding: {int(8 * scale)}px;
          border-radius: {int(36 * scale)}px; background: {pal["pill"]};
          box-shadow: 0 12px 26px rgba(40,25,20,0.18);
        }}
        .cc-size-inner {{
          border: 3px dashed {pal["mid"]}; border-radius: {int(28 * scale)}px;
          padding: {int(18 * scale)}px {int(22 * scale)}px {int(20 * scale)}px; text-align: center; position: relative;
        }}
        .cc-size-lbl {{ font-size: {int(26 * scale)}px; font-weight: 800; color: {pal["mid"]}; }}
        .cc-size-val {{
          font-family: 'SPRubik', sans-serif;
          font-size: {int(64 * scale)}px; font-weight: 900; line-height: 1.05; color: {pal["dark"]}; margin-top: {int(4 * scale)}px; white-space: nowrap;
        }}
        .cc-paw {{ position: absolute; right: {int(12 * scale)}px; top: {int(10 * scale)}px; opacity: 0.85; }}
        </style>
        <div class="canvas">
          <div class="cc-veil"></div>
          <div class="cc-head">
            {f'<div class="cc-title">{escape(title.upper())}</div>' if title else ''}
            {f'<div class="cc-sub-row">{heart}<div class="cc-sub-pill">{escape(subtitle.upper())}</div>{heart}</div>' if subtitle else ''}
          </div>
          <div class="cc-col">{''.join(items_html)}</div>
          {size_html}
        </div>
        """

    elif style_id == "ozon_winter_badge":
        # Ref 2: Rubik Black Italic! Tilted crimson banner + white pill + 2-tier huge temp badge
        title_px = _fit_single_line_px(title, int(94 * scale), 15, int(52 * scale))
        items_html = []
        for idx, text in enumerate(bullets[:3]):
            icon = _svg_icon(_classify_icon(text, idx), "#FFFFFF", int(50 * scale))
            items_html.append(
                f'<div class="wb-item"><div class="wb-ico">{icon}</div>'
                f'<div class="wb-pill">{escape(text)}</div></div>'
            )
        hi_parts = badge_highlight.split(None, 1) if badge_highlight else []
        if len(hi_parts) == 2:
            hi_inner = (
                f'<div class="wb-hi-col">'
                f'<div class="wb-hi-top">{_svg_icon("snow", "#FFFFFF", int(42 * scale))}<span>{escape(hi_parts[0])}</span></div>'
                f'<div class="wb-hi-big">{escape(hi_parts[1])}</div>'
                f'</div>'
                f'{_svg_icon("temp", "#FFFFFF", int(68 * scale))}'
            )
        else:
            hi_inner = f'{_svg_icon("snow", "#FFFFFF", int(54 * scale))}<div class="wb-hi-big">{escape(badge_highlight)}</div>'
        hi_html = f'<div class="wb-hi">{hi_inner}</div>' if badge_highlight else ""
        sz_html = (
            f'<div class="wb-sz"><div class="wb-sz-lbl">{escape(size_badge_label(lang_code, "plural"))}</div><div class="wb-sz-val">{escape(badge_size)}</div></div>'
            if badge_size else ""
        )
        snow_sm = _svg_icon("snow", "#FFFFFF", int(40 * scale))
        body = f"""
        <style>{base_css}
        .canvas {{ font-family: 'SPRubik', sans-serif; }}
        .wb-head {{
          position: absolute; top: {int(22 * scale)}px; left: {int(30 * scale)}px; right: {int(30 * scale)}px;
          display: flex; flex-direction: column; align-items: center;
          transform: rotate(-3deg);
        }}
        .wb-banner {{
          display: inline-flex; align-items: center; gap: {int(18 * scale)}px;
          padding: {int(14 * scale)}px {int(46 * scale)}px; border-radius: {int(36 * scale)}px;
          background: linear-gradient(135deg, #D9202F 0%, #B41522 100%);
          border: 3px solid rgba(255,255,255,0.88);
          box-shadow: 0 14px 32px rgba(180,21,34,0.34);
          font-size: {title_px}px; font-weight: 900; font-style: italic; line-height: 1.02; color: #FFFFFF;
          white-space: nowrap;
        }}
        .wb-sub {{
          margin-top: {int(-8 * scale)}px;
          padding: {int(10 * scale)}px {int(40 * scale)}px; border-radius: 999px;
          background: #FFFFFF; border: 2px solid #E5E7EB;
          box-shadow: 0 10px 24px rgba(15,23,42,0.16);
          font-size: {int(38 * scale)}px; font-weight: 900; font-style: italic; color: #1F2937;
          text-align: center;
        }}
        .wb-col {{
          position: absolute; left: {int(30 * scale)}px; top: {int(height * 0.24)}px; bottom: {int(height * 0.08)}px;
          width: {int(350 * scale)}px;
          display: flex; flex-direction: column; justify-content: space-between;
        }}
        .wb-item {{ position: relative; display: flex; flex-direction: column; align-items: center; }}
        .wb-ico {{
          width: {int(94 * scale)}px; height: {int(94 * scale)}px; border-radius: 50%;
          background: #C81E2B; border: 4px solid #FFFFFF;
          box-shadow: 0 10px 22px rgba(200,30,43,0.30);
          display: flex; align-items: center; justify-content: center;
          position: relative; z-index: 2; margin-bottom: {int(-22 * scale)}px;
        }}
        .wb-pill {{
          width: 100%; padding: {int(32 * scale)}px {int(20 * scale)}px {int(18 * scale)}px;
          border-radius: {int(36 * scale)}px; background: rgba(255,255,255,0.97);
          box-shadow: 0 12px 28px rgba(15,23,42,0.14);
          font-size: {int(30 * scale)}px; font-weight: 800; line-height: 1.16; color: #1F2937; text-align: center;
        }}
        .wb-right {{
          position: absolute; right: {int(30 * scale)}px; top: {int(height * 0.26)}px;
          display: flex; flex-direction: column; align-items: flex-end; gap: {int(22 * scale)}px;
        }}
        .wb-hi {{
          display: inline-flex; align-items: center; gap: {int(14 * scale)}px;
          padding: {int(18 * scale)}px {int(30 * scale)}px; border-radius: {int(44 * scale)}px;
          background: linear-gradient(135deg, #D9202F 0%, #B41522 100%);
          border: 3px solid rgba(255,255,255,0.90);
          box-shadow: 0 14px 30px rgba(180,21,34,0.34);
          color: #FFFFFF; font-style: italic;
        }}
        .wb-hi-col {{ display: flex; flex-direction: column; align-items: center; }}
        .wb-hi-top {{ display: flex; align-items: center; gap: {int(8 * scale)}px; font-size: {int(34 * scale)}px; font-weight: 900; }}
        .wb-hi-big {{ font-size: {int(88 * scale)}px; font-weight: 900; line-height: 0.96; }}
        .wb-sz {{
          padding: {int(18 * scale)}px {int(36 * scale)}px; border-radius: {int(32 * scale)}px;
          background: rgba(255,255,255,0.97); border: 2px solid #E5E7EB;
          box-shadow: 0 12px 28px rgba(15,23,42,0.16); text-align: center;
        }}
        .wb-sz-lbl {{ font-size: {int(28 * scale)}px; font-weight: 800; color: #1F2937; }}
        .wb-sz-val {{
          font-size: {int(78 * scale)}px; font-weight: 900; font-style: italic; color: #C81E2B;
          line-height: 1.02; margin-top: {int(4 * scale)}px;
        }}
        </style>
        <div class="canvas">
          <div class="wb-head">
            {f'<div class="wb-banner">{snow_sm}<span>{escape(title)}</span>{snow_sm}</div>' if title else ''}
            {f'<div class="wb-sub">{escape(subtitle.upper())}</div>' if subtitle else ''}
          </div>
          <div class="wb-col">{''.join(items_html)}</div>
          <div class="wb-right">{hi_html}{sz_html}</div>
        </div>
        """

    elif style_id == "ozon_outdoor_pro":
        # Ref 3: Oswald tall condensed impact headline + frameless Oswald bullets + orange icon boxes
        title_px = _fit_single_line_px(title, int(166 * scale), 10, int(92 * scale))
        items_html = []
        for idx, text in enumerate(bullets[:3]):
            icon = _svg_icon(_classify_icon(text, idx), "#FFFFFF", int(58 * scale))
            sep = '<div class="op-sep"></div>' if idx < len(bullets[:3]) - 1 else ""
            items_html.append(
                f'<div class="op-row"><div class="op-box">{icon}</div>'
                f'<div class="op-txt">{escape(text.upper())}</div></div>{sep}'
            )
        sz_html = f'<div class="op-size">{escape(size_badge_label(lang_code, "upper_plural"))} {escape(badge_size)}</div>' if badge_size else ""
        hi_html = (
            f'<div class="op-hi">{_svg_icon("water", "#FFFFFF", int(40 * scale))}<span>{escape(badge_highlight.upper())}</span></div>'
            if badge_highlight else ""
        )
        body = f"""
        <style>{base_css}
        .canvas {{ font-family: 'SPOswald', 'SPMontserrat', sans-serif; }}
        .op-veil {{
          position: absolute; inset: 0 0 auto 0; height: {int(height * 0.23)}px;
          background: linear-gradient(180deg, rgba(244,247,251,0.92) 0%, rgba(244,247,251,0.56) 58%, rgba(244,247,251,0) 100%);
        }}
        .op-head {{
          position: absolute; top: {int(16 * scale)}px; left: {int(30 * scale)}px; right: {int(30 * scale)}px;
          text-align: center; display: flex; flex-direction: column; align-items: center;
        }}
        .op-title {{
          font-size: {title_px}px; font-weight: 700; line-height: 0.94; color: #18304B;
          letter-spacing: 0.01em; white-space: nowrap;
          -webkit-text-stroke: {int(8 * scale)}px rgba(255,255,255,0.92); paint-order: stroke fill;
          filter: drop-shadow(0 4px 10px rgba(24,48,75,0.16));
        }}
        .op-sub {{
          margin-top: {int(12 * scale)}px;
          padding: {int(8 * scale)}px {int(36 * scale)}px; border-radius: {int(12 * scale)}px;
          background: linear-gradient(135deg, #F97316 0%, #C2410C 100%);
          font-family: 'SPMontserrat', sans-serif;
          font-size: {int(34 * scale)}px; font-weight: 800; color: #FFFFFF;
          box-shadow: 0 10px 22px rgba(194,65,12,0.28);
        }}
        .op-col {{
          position: absolute; left: {int(32 * scale)}px; top: {int(height * 0.245)}px; bottom: {int(height * 0.11)}px;
          width: {int(385 * scale)}px;
          display: flex; flex-direction: column; justify-content: flex-start; gap: {int(22 * scale)}px;
        }}
        .op-size {{
          align-self: flex-start;
          padding: {int(14 * scale)}px {int(24 * scale)}px; border-radius: {int(12 * scale)}px;
          background: linear-gradient(135deg, #F97316 0%, #C2410C 100%);
          font-family: 'SPMontserrat', sans-serif;
          font-size: {int(30 * scale)}px; font-weight: 800; color: #FFFFFF;
          box-shadow: 0 10px 20px rgba(194,65,12,0.28);
        }}
        .op-row {{ display: flex; align-items: center; gap: {int(16 * scale)}px; }}
        .op-box {{
          width: {int(100 * scale)}px; height: {int(100 * scale)}px; flex-shrink: 0;
          border-radius: {int(16 * scale)}px;
          background: linear-gradient(135deg, #EA580C 0%, #9A3412 100%);
          border: 2px solid rgba(255,255,255,0.65);
          box-shadow: 0 10px 20px rgba(154,52,18,0.26);
          display: flex; align-items: center; justify-content: center;
        }}
        .op-txt {{
          font-size: {int(40 * scale)}px; font-weight: 700; line-height: 1.06; color: #18304B;
          text-shadow: 0 1px 14px rgba(255,255,255,0.96), 0 0 8px rgba(255,255,255,0.96);
        }}
        .op-sep {{ width: {int(330 * scale)}px; height: 2px; background: rgba(24,48,75,0.35); }}
        .op-hi {{
          position: absolute; left: {int(32 * scale)}px; bottom: {int(34 * scale)}px;
          display: inline-flex; align-items: center; gap: {int(12 * scale)}px;
          padding: {int(14 * scale)}px {int(28 * scale)}px; border-radius: {int(12 * scale)}px;
          background: linear-gradient(135deg, #F97316 0%, #C2410C 100%);
          font-family: 'SPMontserrat', sans-serif;
          font-size: {int(32 * scale)}px; font-weight: 800; color: #FFFFFF;
          box-shadow: 0 10px 22px rgba(194,65,12,0.30);
        }}
        </style>
        <div class="canvas">
          <div class="op-veil"></div>
          <div class="op-head">
            {f'<div class="op-title">{escape(title.upper())}</div>' if title else ''}
            {f'<div class="op-sub">{escape(subtitle.upper())}</div>' if subtitle else ''}
          </div>
          <div class="op-col">{sz_html}{''.join(items_html)}</div>
          {hi_html}
        </div>
        """

    else:
        # editorial
        cols_html = "".join(f'<div class="ed-col">{escape(b)}</div>' for b in bullets[:3])
        body = f"""
        <style>{base_css}
        .canvas {{ font-family: 'SPMontserrat', sans-serif; }}
        .ed-top {{
          position: absolute; inset: 0 0 auto 0; height: {int(height * 0.22)}px;
          background: linear-gradient(180deg, rgba(245,238,228,0.92) 0%, rgba(245,238,228,0) 100%);
          padding-top: {int(36 * scale)}px; text-align: center;
        }}
        .ed-title {{ font-family: Georgia, "Times New Roman", serif; font-size: {int(72 * scale)}px; font-weight: 700; color: #2A1C13; }}
        .ed-line {{ width: {int(220 * scale)}px; height: 2px; background: #B08656; margin: {int(14 * scale)}px auto; }}
        .ed-sub {{ font-size: {int(28 * scale)}px; font-weight: 700; letter-spacing: 0.12em; color: #5F442E; }}
        .ed-bar {{
          position: absolute; left: {int(56 * scale)}px; right: {int(56 * scale)}px; bottom: {int(48 * scale)}px;
          display: grid; grid-template-columns: repeat({max(1, len(bullets[:3]))}, 1fr);
          background: rgba(250,245,238,0.88); backdrop-filter: blur(12px);
          border: 2px solid rgba(186,150,108,0.75); border-radius: {int(20 * scale)}px;
          padding: {int(28 * scale)}px {int(18 * scale)}px;
        }}
        .ed-col {{
          text-align: center; font-size: {int(28 * scale)}px; font-weight: 800; color: #2A1C13;
          padding: 0 {int(16 * scale)}px;
        }}
        .ed-col + .ed-col {{ border-left: 2px solid rgba(186,150,108,0.5); }}
        </style>
        <div class="canvas">
          <div class="ed-top">
            {f'<div class="ed-title">{escape(title.upper())}</div>' if title else ''}
            {f'<div class="ed-line"></div><div class="ed-sub">{escape(subtitle.upper())}</div>' if subtitle else ''}
          </div>
          {f'<div class="ed-bar">{cols_html}</div>' if bullets else ''}
        </div>
        """

    return f"<!doctype html><html><head><meta charset='utf-8'>{body}</head></html>"


def render_selling_point_html(
    *,
    source_path: Path,
    output_path: Path,
    copy_data: Mapping[str, Any],
    style_id: str,
    width: int,
    height: int,
    browser_bin: str | None = None,
    lang_code: str = "ru",
) -> bool:
    chrome = browser_bin or find_headless_browser()
    if not chrome:
        return False

    bg_data_url = _image_to_data_url(source_path)
    palette = _extract_garment_palette(source_path)
    html_doc = build_selling_point_html(
        bg_data_url=bg_data_url,
        width=width,
        height=height,
        style_id=style_id,
        copy_data=copy_data,
        palette=palette,
        lang_code=lang_code,
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        html_path = tmp_dir / "card.html"
        png_path = tmp_dir / "card.png"
        html_path.write_text(html_doc, encoding="utf-8")
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            f"--screenshot={png_path}",
            html_path.as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode != 0 or not png_path.is_file():
            return False
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            if rgb.size != (width, height):
                rgb = rgb.resize((width, height), Image.Resampling.LANCZOS)
            rgb.save(output_path, format="JPEG", quality=94, optimize=True)
        return True
