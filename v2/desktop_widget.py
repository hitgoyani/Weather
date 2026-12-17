"""Native Windows 11 Liquid Glass & GPT-Dot desktop/wallpaper weather widget.

Renders 2x-supersampled frosted glass with real desktop wallpaper refraction
using Win32 UpdateLayeredWindow (per-pixel RGBA alpha) and optional Progman
live-on-wallpaper parenting — zero extra dependencies beyond Pillow & NumPy.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import sys
import threading
import time
import tomllib
import tkinter as tk
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import simpledialog
from typing import Any

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

if sys.platform != "win32":
    raise SystemExit("desktop_widget.py is designed for Windows 10/11.")

# Enable crisp per-monitor HiDPI rendering before creating any window
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / ".widget_state.json"
SECRETS_FILE = BASE_DIR / ".streamlit" / "secrets.toml"
OWM_BASE = "https://api.openweathermap.org"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

DEFAULT_STATE: dict[str, Any] = {
    "city": "Surat",
    "pinned_cities": ["Surat", "Mumbai", "New Delhi", "London", "Tokyo", "New York"],
    "skin": "card",          # "card" | "hud" | "dot" | "pill"
    "expanded_skin": "card", # remembered when collapsing to "dot" / "pill"
    "placement": "wallpaper",# "wallpaper" | "floating" | "bottom"
    "frost": "balanced",     # "balanced" | "light" | "midnight"
    "temp_unit": "°C",       # "°C" | "°F"
    "wind_unit": "m/s",      # "m/s" | "km/h" | "mph"
    "x": None,
    "y": None,
}

# Win32 Constants
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOP = 0
HWND_BOTTOM = 1
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SPI_GETDESKWALLPAPER = 0x0073
SM_CXSCREEN = 0
SM_CYSCREEN = 1
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


def load_widget_state() -> dict[str, Any]:
    state = DEFAULT_STATE.copy()
    if STATE_FILE.exists():
        try:
            loaded = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update(loaded)
        except Exception:
            pass
    return state


def save_widget_state(state: dict[str, Any]) -> None:
    try:
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_api_key() -> str:
    if SECRETS_FILE.exists():
        try:
            data = tomllib.loads(SECRETS_FILE.read_text(encoding="utf-8"))
            key = str(data.get("OPENWEATHER_API_KEY", "")).strip()
            if key:
                return key
        except Exception:
            pass
    return (os.getenv("OPENWEATHER_API_KEY") or os.getenv("WEATHER_API_KEY") or "").strip()


def save_api_key(api_key: str) -> None:
    """Persist API key locally into v2/.streamlit/secrets.toml for future launches."""
    try:
        SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_FILE.write_text(f'OPENWEATHER_API_KEY = "{api_key.strip()}"\n', encoding="utf-8")
    except Exception:
        pass


def _load_font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = Path("C:/Windows/Fonts") / filename
    try:
        if path.exists():
            return ImageFont.truetype(str(path), size)
    except Exception:
        pass
    try:
        return ImageFont.truetype("segoeui.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _get_desktop_wallpaper(screen_w: int, screen_h: int) -> Image.Image | None:
    """Load and aspect-fill the active Windows desktop wallpaper."""
    candidates: list[Path] = []
    buf = ctypes.create_unicode_buffer(260)
    if user32.SystemParametersInfoW(SPI_GETDESKWALLPAPER, 260, buf, 0) and buf.value:
        candidates.append(Path(buf.value))
    tw = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Themes\TranscodedWallpaper"))
    candidates.append(tw)

    for p in candidates:
        if p.exists():
            try:
                src = Image.open(p).convert("RGB")
                sw, sh = src.size
                scale = max(screen_w / sw, screen_h / sh)
                nw, nh = int(round(sw * scale)), int(round(sh * scale))
                resized = src.resize((nw, nh), Image.Resampling.BILINEAR)
                left = (nw - screen_w) // 2
                top = (nh - screen_h) // 2
                return resized.crop((left, top, left + screen_w, top + screen_h))
            except Exception:
                continue
    return None


def fetch_widget_weather(city: str, api_key: str) -> dict[str, Any]:
    """Fetch current, 5-day forecast, AQI, and UV for the desktop widget."""
    if not api_key:
        return {"error": "Missing OPENWEATHER_API_KEY in v2/.streamlit/secrets.toml"}

    try:
        geo = requests.get(
            f"{OWM_BASE}/geo/1.0/direct",
            params={"q": city, "limit": 1, "appid": api_key},
            timeout=8,
        )
        lat, lon = None, None
        resolved_label = city
        # Match primary city just like v2/weather_api.py
        cur_resp = requests.get(
            f"{OWM_BASE}/data/2.5/weather",
            params={"q": city, "appid": api_key, "units": "metric"},
            timeout=8,
        )
        if cur_resp.status_code == 200:
            cur = cur_resp.json()
            lat = float(cur["coord"]["lat"])
            lon = float(cur["coord"]["lon"])
            resolved_label = f"{cur.get('name', city)}, {cur.get('sys', {}).get('country', '')}".strip(", ")
        elif geo.status_code == 200 and geo.json():
            g0 = geo.json()[0]
            lat, lon = float(g0["lat"]), float(g0["lon"])
            cur_resp = requests.get(
                f"{OWM_BASE}/data/2.5/weather",
                params={"lat": lat, "lon": lon, "appid": api_key, "units": "metric"},
                timeout=8,
            )
            if cur_resp.status_code != 200:
                return {"error": f"City '{city}' not found"}
            cur = cur_resp.json()
            resolved_label = f"{cur.get('name', city)}, {cur.get('sys', {}).get('country', '')}".strip(", ")
        else:
            return {"error": f"City '{city}' not found"}

        fc_resp = requests.get(
            f"{OWM_BASE}/data/2.5/forecast",
            params={"lat": lat, "lon": lon, "appid": api_key, "units": "metric"},
            timeout=8,
        )
        fc_list = fc_resp.json().get("list", []) if fc_resp.status_code == 200 else []

        aqi_val = None
        air_resp = requests.get(
            f"{OWM_BASE}/data/2.5/air_pollution",
            params={"lat": lat, "lon": lon, "appid": api_key},
            timeout=6,
        )
        if air_resp.status_code == 200 and air_resp.json().get("list"):
            aqi_val = int(air_resp.json()["list"][0]["main"]["aqi"])

        uv_val = None
        try:
            om = requests.get(
                OPEN_METEO_URL,
                params={"latitude": round(lat, 3), "longitude": round(lon, 3), "current": "uv_index"},
                timeout=5,
            )
            if om.status_code == 200:
                uv_val = om.json().get("current", {}).get("uv_index")
        except Exception:
            pass

        tz_sec = int(cur.get("timezone", 0))
        tz = timezone(timedelta(seconds=tz_sec))
        hourly: list[dict[str, Any]] = []
        for item in fc_list[:6]:
            dt_l = datetime.fromtimestamp(int(item["dt"]), tz=tz)
            w0 = (item.get("weather") or [{}])[0]
            hourly.append(
                {
                    "label": dt_l.strftime("%I%p").lstrip("0"),
                    "temp_c": float(item["main"]["temp"]),
                    "cond": str(w0.get("main", "Clear")),
                    "icon": str(w0.get("icon", "01d")),
                    "pop": round(float(item.get("pop", 0)) * 100),
                }
            )

        # Group daily highs/lows
        daily_map: dict[str, dict[str, Any]] = {}
        for item in fc_list:
            dt_l = datetime.fromtimestamp(int(item["dt"]), tz=tz)
            dk = dt_l.strftime("%Y-%m-%d")
            w0 = (item.get("weather") or [{}])[0]
            t_min = float(item["main"]["temp_min"])
            t_max = float(item["main"]["temp_max"])
            if dk not in daily_map:
                daily_map[dk] = {
                    "day": "TODAY" if len(daily_map) == 0 else dt_l.strftime("%a").upper(),
                    "low_c": t_min,
                    "high_c": t_max,
                    "cond": str(w0.get("main", "Clear")),
                    "icon": str(w0.get("icon", "01d")),
                }
            else:
                daily_map[dk]["low_c"] = min(daily_map[dk]["low_c"], t_min)
                daily_map[dk]["high_c"] = max(daily_map[dk]["high_c"], t_max)
                if str(w0.get("icon", "")).endswith("d"):
                    daily_map[dk]["cond"] = str(w0.get("main", "Clear"))
                    daily_map[dk]["icon"] = str(w0.get("icon", "01d"))

        w_main = (cur.get("weather") or [{}])[0]
        main_obj = cur.get("main", {})
        daily_list = list(daily_map.values())[:4]
        today_hi = daily_list[0]["high_c"] if daily_list else float(main_obj.get("temp_max", main_obj.get("temp", 0)))
        today_lo = daily_list[0]["low_c"] if daily_list else float(main_obj.get("temp_min", main_obj.get("temp", 0)))

        return {
            "label": resolved_label,
            "temp_c": float(main_obj.get("temp", 0)),
            "feels_c": float(main_obj.get("feels_like", 0)),
            "high_c": max(today_hi, float(main_obj.get("temp", 0))),
            "low_c": min(today_lo, float(main_obj.get("temp", 0))),
            "humidity": int(main_obj.get("humidity", 0)),
            "wind_ms": float(cur.get("wind", {}).get("speed", 0)),
            "pressure": int(main_obj.get("pressure", 1013)),
            "cond": str(w_main.get("main", "Clear")),
            "desc": str(w_main.get("description", "Clear")).title(),
            "icon": str(w_main.get("icon", "01d")),
            "tz_sec": tz_sec,
            "aqi": aqi_val,
            "uv": uv_val,
            "hourly": hourly,
            "daily": daily_list,
            "updated": datetime.now().strftime("%I:%M %p").lstrip("0"),
        }
    except Exception as exc:
        return {"error": f"Fetch failed: {exc}"}


def _fmt_temp(temp_c: float, unit: str) -> str:
    val = temp_c * 9.0 / 5.0 + 32.0 if unit == "°F" else temp_c
    return f"{round(val)}°"


def _fmt_wind(wind_ms: float, unit: str) -> str:
    if unit == "km/h":
        return f"{round(wind_ms * 3.6)} km/h"
    if unit == "mph":
        return f"{round(wind_ms * 2.23694)} mph"
    return f"{wind_ms:.1f} m/s"


def _draw_weather_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, cond: str, icon_code: str) -> None:
    """Draw a crisp glossy vector weather icon centered at (cx, cy) with radius r."""
    is_night = icon_code.endswith("n")
    has_cloud = cond in ("Clouds", "Rain", "Drizzle", "Thunderstorm", "Snow", "Mist", "Fog", "Haze")

    # Sun or Moon orb
    if cond in ("Clear", "Clouds") or not has_cloud:
        if is_night:
            # Glowing crescent moon
            mx, my = (cx - int(r * 0.15), cy - int(r * 0.15)) if has_cloud else (cx, cy)
            mr = int(r * 0.56)
            draw.ellipse([mx - mr - 8, my - mr - 8, mx + mr + 8, my + mr + 8], fill=(147, 197, 253, 55))
            draw.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=(226, 232, 240, 255))
            draw.ellipse([mx - int(mr * 0.2), my - mr - int(mr * 0.25), mx + mr + int(mr * 0.3), my + mr - int(mr * 0.25)], fill=(30, 41, 59, 175))
        else:
            sx, sy = (cx - int(r * 0.22), cy - int(r * 0.18)) if has_cloud else (cx, cy)
            sr = int(r * 0.62)
            draw.ellipse([sx - sr - 10, sy - sr - 10, sx + sr + 10, sy + sr + 10], fill=(251, 191, 36, 55))
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(245, 158, 11, 255))
            draw.ellipse([sx - int(sr * 0.85), sy - int(sr * 0.85), sx + int(sr * 0.65), sy + int(sr * 0.65)], fill=(253, 224, 71, 255))

    if cond in ("Mist", "Fog", "Haze", "Smoke"):
        # Soft translucent mist streaks over sun/moon glow
        for idx, (offset, w_fac) in enumerate([(0.06, 0.72), (0.28, 0.86), (0.50, 0.64)]):
            y = cy + int(r * offset)
            w_half = int(r * w_fac)
            h_bar = max(3, int(r * 0.11))
            draw.rounded_rectangle(
                [cx - w_half, y - h_bar, cx + w_half, y + h_bar],
                radius=h_bar,
                fill=(226, 232, 240, 215 - idx * 20),
            )
        return

    if has_cloud:
        cw = int(r * 0.9)
        ch = int(r * 0.45)
        ox = cx + (int(r * 0.12) if cond == "Clouds" else 0)
        oy = cy + (int(r * 0.16) if cond == "Clouds" else -int(r * 0.05))
        cloud_col = (148, 163, 184, 245) if cond == "Thunderstorm" else (248, 250, 252, 245)
        shadow_col = (203, 213, 225, 240) if cond != "Thunderstorm" else (100, 116, 139, 240)

        # Puff lobes + smooth base
        draw.ellipse([ox - int(cw * 0.68), oy - int(ch * 0.72), ox + int(cw * 0.1), oy + int(ch * 0.52)], fill=cloud_col)
        draw.ellipse([ox - int(cw * 0.12), oy - int(ch * 0.95), ox + int(cw * 0.58), oy + int(ch * 0.45)], fill=cloud_col)
        draw.rounded_rectangle([ox - int(cw * 0.78), oy - int(ch * 0.18), ox + int(cw * 0.78), oy + int(ch * 0.58)], radius=int(ch * 0.38), fill=shadow_col)
        draw.rounded_rectangle([ox - int(cw * 0.76), oy - int(ch * 0.22), ox + int(cw * 0.76), oy + int(ch * 0.46)], radius=int(ch * 0.34), fill=cloud_col)

        if cond in ("Rain", "Drizzle", "Thunderstorm"):
            for dx in (-0.38, 0.0, 0.38):
                rx = ox + int(cw * dx)
                ry = oy + int(ch * 0.74)
                draw.line([(rx, ry), (rx - int(r * 0.1), ry + int(r * 0.32))], fill=(56, 189, 248, 245), width=max(3, int(r * 0.1)))
        if cond == "Thunderstorm":
            bx, by = ox, oy + int(ch * 0.55)
            bolt = [(bx + 4, by), (bx - 8, by + int(r * 0.26)), (bx + 1, by + int(r * 0.26)), (bx - 7, by + int(r * 0.55)), (bx + 12, by + int(r * 0.18)), (bx + 3, by + int(r * 0.18))]
            draw.polygon(bolt, fill=(250, 204, 21, 255))
        if cond == "Snow":
            for dx in (-0.38, 0.0, 0.38):
                sx = ox + int(cw * dx)
                sy = oy + int(ch * 0.88)
                sr = max(4, int(r * 0.1))
                draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255, 245))


def _draw_droplet(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int) -> None:
    """Draw a clean vector water droplet icon."""
    s = size
    draw.polygon([(cx, cy - s), (cx - int(s * 0.72), cy + int(s * 0.18)), (cx + int(s * 0.72), cy + int(s * 0.18))], fill=(56, 189, 248, 245))
    draw.ellipse([cx - int(s * 0.74), cy - int(s * 0.22), cx + int(s * 0.74), cy + int(s * 0.88)], fill=(56, 189, 248, 245))


def _draw_action_glyph(draw: ImageDraw.ImageDraw, cx: int, cy: int, act: str, color: tuple[int, int, int, int]) -> None:
    """Draw crisp vector icons inside top-right glass control buttons (no tofu font glyphs)."""
    if act == "collapse":
        draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=color)
    elif act == "cycle_skin":
        # Stacked card / layout icon
        draw.rounded_rectangle([cx - 7, cy - 6, cx + 7, cy + 6], radius=3, outline=color, width=2)
        draw.line([(cx - 7, cy - 1), (cx + 7, cy - 1)], fill=color, width=2)
    elif act == "refresh":
        # Circular refresh arc + arrowhead
        draw.arc([cx - 6, cy - 6, cx + 6, cy + 6], start=35, end=315, fill=color, width=2)
        draw.polygon([(cx + 7, cy - 5), (cx + 7, cy + 1), (cx + 2, cy - 1)], fill=color)


def _build_glass_canvas(
    width: int,
    height: int,
    radius: int,
    wallpaper: Image.Image | None,
    wx: int,
    wy: int,
    frost: str,
    accent_rgb: tuple[int, int, int],
) -> tuple[Image.Image, int]:
    """Create a 2x-supersampled Liquid Glass canvas refracting the real desktop wallpaper."""
    S = 2
    W, H = width * S, height * S
    pad = 14 * S  # soft outer shadow margin
    inner_w, inner_h = W - pad * 2, H - pad * 2
    rad = radius * S

    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # Soft outer shadow
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    s_draw.rounded_rectangle([pad, pad + 6 * S, W - pad, H - pad + 6 * S], radius=rad, fill=(2, 6, 23, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10 * S))
    base = Image.alpha_composite(base, shadow)

    # Glass interior: live wallpaper crop blurred + color-boosted, or fallback atmospheric gradient
    frost_cfg = {
        "balanced": ((15, 23, 42, 135), (255, 255, 255, 72)),
        "light": ((248, 250, 252, 95), (255, 255, 255, 110)),
        "midnight": ((8, 13, 28, 185), (255, 255, 255, 55)),
    }.get(frost, ((15, 23, 42, 135), (255, 255, 255, 72)))
    tint_rgba, rim_rgba = frost_cfg

    glass = Image.new("RGBA", (inner_w, inner_h), tint_rgba)
    if wallpaper is not None:
        sw, sh = wallpaper.size
        cx0 = max(0, min(sw - 1, wx + pad // S))
        cy0 = max(0, min(sh - 1, wy + pad // S))
        cx1 = max(cx0 + 1, min(sw, cx0 + width - (2 * pad // S)))
        cy1 = max(cy0 + 1, min(sh, cy0 + height - (2 * pad // S)))
        crop = wallpaper.crop((cx0, cy0, cx1, cy1)).resize((inner_w, inner_h), Image.Resampling.BILINEAR)
        crop = crop.filter(ImageFilter.GaussianBlur(24 * S))
        crop = ImageEnhance.Color(crop).enhance(1.32)
        crop_rgba = crop.convert("RGBA")
        # Composite translucent tint over real refracted wallpaper
        tint_layer = Image.new("RGBA", (inner_w, inner_h), tint_rgba)
        glass = Image.alpha_composite(crop_rgba, tint_layer)
    else:
        # Fallback rich translucent glass tint
        tint_layer = Image.new("RGBA", (inner_w, inner_h), (18, 29, 58, 195))
        glass = tint_layer

    # Subtle ambient weather glow in top-right / top-left corner of the glass
    glow = Image.new("RGBA", (inner_w, inner_h), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(glow)
    gr = int(min(inner_w, inner_h) * 0.72)
    g_draw.ellipse([inner_w - gr, -gr // 2, inner_w + gr // 2, gr], fill=(*accent_rgb, 68))
    glow = glow.filter(ImageFilter.GaussianBlur(28 * S))
    glass = Image.alpha_composite(glass, glow)

    # Top liquid-glass specular sheen
    sheen = Image.new("RGBA", (inner_w, inner_h), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(sheen)
    sh_draw.ellipse([-inner_w // 4, -inner_h // 2, inner_w + inner_w // 4, inner_h // 3], fill=(255, 255, 255, 26))
    sheen = sheen.filter(ImageFilter.GaussianBlur(12 * S))
    glass = Image.alpha_composite(glass, sheen)

    # Clip glass to smooth rounded rectangle
    mask = Image.new("L", (inner_w, inner_h), 0)
    m_draw = ImageDraw.Draw(mask)
    m_draw.rounded_rectangle([0, 0, inner_w - 1, inner_h - 1], radius=rad, fill=255)
    clipped = Image.new("RGBA", (inner_w, inner_h), (0, 0, 0, 0))
    clipped.paste(glass, (0, 0), mask)
    base.alpha_composite(clipped, (pad, pad))

    # Crisp 1px Liquid Glass refractive border highlight
    b_draw = ImageDraw.Draw(base)
    b_draw.rounded_rectangle([pad, pad, W - pad - 1, H - pad - 1], radius=rad, outline=rim_rgba, width=max(2, int(1.5 * S)))

    return base, pad


def render_widget_image(
    weather: dict[str, Any],
    state: dict[str, Any],
    wallpaper: Image.Image | None,
    wx: int,
    wy: int,
) -> tuple[Image.Image, list[tuple[tuple[int, int, int, int], str]]]:
    """Render the active widget skin into a crisp RGBA PIL Image + clickable hotspot rects."""
    S = 2
    skin = state.get("skin", "card")
    frost = state.get("frost", "balanced")
    t_unit = state.get("temp_unit", "°C")
    w_unit = state.get("wind_unit", "m/s")
    text_main = (15, 23, 42, 245) if frost == "light" else (248, 250, 252, 250)
    text_sub = (51, 65, 85, 220) if frost == "light" else (203, 213, 225, 215)

    cond = weather.get("cond", "Clear")
    icon = weather.get("icon", "01d")
    temp_c = float(weather.get("temp_c", 0.0))
    if cond == "Thunderstorm":
        accent = (167, 139, 250)
    elif cond in ("Rain", "Drizzle"):
        accent = (56, 189, 248)
    elif icon.endswith("n"):
        accent = (96, 165, 250)
    elif temp_c >= 30:
        accent = (251, 146, 60)
    else:
        accent = (250, 204, 21)

    hotspots: list[tuple[tuple[int, int, int, int], str]] = []

    if skin == "dot":
        # GPT-style glowing floating liquid-glass orb
        W_log, H_log = 86, 86
        canvas, pad = _build_glass_canvas(W_log, H_log, 29, wallpaper, wx, wy, frost, accent)
        d = ImageDraw.Draw(canvas)
        cx, cy = canvas.width // 2, canvas.height // 2
        _draw_weather_icon(d, cx, cy - 22, 20, cond, icon)
        f_temp = _load_font("segoeuib.ttf", 28)
        t_str = _fmt_temp(temp_c, t_unit)
        bbox = d.textbbox((0, 0), t_str, font=f_temp)
        tw = bbox[2] - bbox[0]
        d.text((cx - tw // 2, cy + 4), t_str, font=f_temp, fill=text_main)
        hotspots.append(((0, 0, W_log, H_log), "expand"))
        return canvas.resize((W_log, H_log), Image.Resampling.LANCZOS), hotspots

    if skin == "pill":
        # Compact GPT Companion Pill
        W_log, H_log = 204, 68
        canvas, pad = _build_glass_canvas(W_log, H_log, 22, wallpaper, wx, wy, frost, accent)
        d = ImageDraw.Draw(canvas)
        cy = canvas.height // 2
        _draw_weather_icon(d, pad + 36, cy, 24, cond, icon)
        f_temp = _load_font("segoeuib.ttf", 34)
        f_city = _load_font("seguisb.ttf", 22)
        t_str = _fmt_temp(temp_c, t_unit)
        d.text((pad + 76, cy - 22), t_str, font=f_temp, fill=text_main)
        city_short = weather.get("label", state["city"]).split(",")[0][:11]
        d.text((pad + 148, cy - 14), city_short, font=f_city, fill=text_sub)
        hotspots.append(((0, 0, W_log, H_log), "expand"))
        return canvas.resize((W_log, H_log), Image.Resampling.LANCZOS), hotspots

    if skin == "hud":
        # Vertical Live-on-Wallpaper HUD (Image 2 inspiration)
        W_log, H_log = 296, 376
        canvas, pad = _build_glass_canvas(W_log, H_log, 24, wallpaper, wx, wy, frost, accent)
        d = ImageDraw.Draw(canvas)
        inner_l = pad + 26
        inner_r = canvas.width - pad - 26

        f_city = _load_font("seguisb.ttf", 24)
        f_clock = _load_font("segoeuib.ttf", 72)
        f_date = _load_font("segoeui.ttf", 22)
        f_temp = _load_font("segoeuib.ttf", 62)
        f_cond = _load_font("seguisb.ttf", 22)
        f_sm = _load_font("segoeui.ttf", 19)
        f_xs = _load_font("seguisb.ttf", 17)

        # Header location + control pills
        city_txt = weather.get("label", state["city"])[:20]
        d.text((inner_l, pad + 20), city_txt, font=f_city, fill=text_main)

        # 3 small circular action pills top-right: Dot, Switch Skin, Refresh
        btns = ["collapse", "cycle_skin", "refresh"]
        bx = inner_r - 36
        for act in reversed(btns):
            d.ellipse([bx, pad + 16, bx + 36, pad + 52], fill=(255, 255, 255, 34), outline=(255, 255, 255, 65), width=2)
            _draw_action_glyph(d, bx + 18, pad + 34, act, text_main)
            hotspots.append(((bx // S, (pad + 16) // S, (bx + 36) // S, (pad + 52) // S), act))
            bx -= 44

        # Live city local clock
        tz = timezone(timedelta(seconds=int(weather.get("tz_sec", 0))))
        now_local = datetime.now(tz=tz)
        d.text((inner_l, pad + 68), now_local.strftime("%H:%M"), font=f_clock, fill=text_main)
        d.text((inner_l, pad + 148), now_local.strftime("%A, %B %d"), font=f_date, fill=text_sub)

        # Current Temperature + Icon
        d.text((inner_l, pad + 190), f"{_fmt_temp(temp_c, t_unit)}{t_unit[1:]}", font=f_temp, fill=text_main)
        _draw_weather_icon(d, inner_r - 42, pad + 226, 34, cond, icon)
        d.text((inner_l, pad + 260), f"{weather.get('desc', cond)} · Feels {_fmt_temp(weather.get('feels_c', temp_c), t_unit)}", font=f_cond, fill=text_sub)

        # Clickable temp area toggles C/F
        hotspots.append(((inner_l // S, (pad + 190) // S, (inner_l + 150) // S, (pad + 264) // S), "toggle_unit"))

        # 3 Mini Glass Tiles: Humidity, Wind, AQI
        tile_y0, tile_y1 = pad + 308, pad + 394
        tile_w = (inner_r - inner_l - 24) // 3
        aqi_str = f"{weather['aqi']}/5" if weather.get("aqi") else "—"
        tiles = [
            ("HUMIDITY", f"{weather.get('humidity', 0)}%"),
            ("WIND", _fmt_wind(float(weather.get("wind_ms", 0)), w_unit)),
            ("AQI", aqi_str),
        ]
        for idx, (lbl, val) in enumerate(tiles):
            tx0 = inner_l + idx * (tile_w + 12)
            d.rounded_rectangle([tx0, tile_y0, tx0 + tile_w, tile_y1], radius=16, fill=(255, 255, 255, 24), outline=(255, 255, 255, 42), width=2)
            d.text((tx0 + 14, tile_y0 + 14), lbl, font=f_xs, fill=text_sub)
            d.text((tx0 + 14, tile_y0 + 44), val, font=f_cond, fill=text_main)

        # 4-Day Forecast Tiles
        dy0, dy1 = pad + 414, pad + 592
        daily = weather.get("daily", [])[:4]
        if daily:
            dw = (inner_r - inner_l - 12 * (len(daily) - 1)) // len(daily)
            for idx, day_item in enumerate(daily):
                dx0 = inner_l + idx * (dw + 12)
                d.rounded_rectangle([dx0, dy0, dx0 + dw, dy1], radius=16, fill=(255, 255, 255, 22), outline=(255, 255, 255, 38), width=2)
                d.text((dx0 + 14, dy0 + 12), day_item["day"], font=f_xs, fill=text_sub)
                _draw_weather_icon(d, dx0 + dw // 2, dy0 + 82, 24, day_item["cond"], day_item["icon"])
                hi = _fmt_temp(day_item["high_c"], t_unit)
                lo = _fmt_temp(day_item["low_c"], t_unit)
                hl_str = f"{hi} / {lo}"
                hb = d.textbbox((0, 0), hl_str, font=f_xs)
                d.text((dx0 + dw // 2 - (hb[2] - hb[0]) // 2, dy0 + 132), hl_str, font=f_xs, fill=text_main)

        # Subtle footer
        d.text((inner_l, H_log * S - pad - 42), f"Updated {weather.get('updated', '')}", font=f_xs, fill=text_sub)
        return canvas.resize((W_log, H_log), Image.Resampling.LANCZOS), hotspots

    # Default: Wide Liquid Glass Card (Image 1 inspiration)
    W_log, H_log = 460, 214
    canvas, pad = _build_glass_canvas(W_log, H_log, 24, wallpaper, wx, wy, frost, accent)
    d = ImageDraw.Draw(canvas)
    inner_l = pad + 32
    inner_r = canvas.width - pad - 32

    f_city = _load_font("seguisb.ttf", 28)
    f_temp = _load_font("segoeuib.ttf", 88)
    f_unit = _load_font("seguisb.ttf", 26)
    f_cond = _load_font("seguisb.ttf", 25)
    f_sm = _load_font("segoeui.ttf", 22)
    f_xs = _load_font("seguisb.ttf", 20)

    # Top-left: Glossy Weather Icon + City + Big Temperature + C/F toggle
    _draw_weather_icon(d, inner_l + 46, pad + 74, 44, cond, icon)
    d.text((inner_l + 112, pad + 22), weather.get("label", state["city"])[:22], font=f_city, fill=text_main)
    t_str = _fmt_temp(temp_c, t_unit).rstrip("°")
    d.text((inner_l + 110, pad + 52), t_str, font=f_temp, fill=text_main)
    tb = d.textbbox((inner_l + 110, pad + 52), t_str, font=f_temp)
    ux = tb[2] + 10
    d.text((ux, pad + 64), "°C", font=f_unit, fill=text_main if t_unit == "°C" else text_sub)
    d.text((ux, pad + 98), "°F", font=f_unit, fill=text_main if t_unit == "°F" else text_sub)
    hotspots.append(((ux // S, (pad + 60) // S, (ux + 44) // S, (pad + 132) // S), "toggle_unit"))

    # Top-right: Mini controls + AQI / Humidity + Condition + High/Low
    btns = ["collapse", "cycle_skin", "refresh"]
    bx = inner_r - 34
    for act in reversed(btns):
        d.ellipse([bx, pad + 16, bx + 34, pad + 50], fill=(255, 255, 255, 32), outline=(255, 255, 255, 62), width=2)
        _draw_action_glyph(d, bx + 17, pad + 33, act, text_main)
        hotspots.append(((bx // S, (pad + 16) // S, (bx + 34) // S, (pad + 50) // S), act))
        bx -= 42

    aqi_txt = f"AQI {weather['aqi']}/5" if weather.get("aqi") else "AQI —"
    hum_txt = f"{weather.get('humidity', 0)}%"
    hb_hum = d.textbbox((0, 0), hum_txt, font=f_sm)
    hum_w = hb_hum[2] - hb_hum[0]
    d.text((inner_r - hum_w, pad + 62), hum_txt, font=f_sm, fill=text_main)
    _draw_droplet(d, inner_r - hum_w - 14, pad + 74, 8)
    ab_aqi = d.textbbox((0, 0), aqi_txt, font=f_sm)
    d.text((inner_r - hum_w - 34 - (ab_aqi[2] - ab_aqi[0]), pad + 62), aqi_txt, font=f_sm, fill=text_main)

    desc_txt = weather.get("desc", cond)
    db = d.textbbox((0, 0), desc_txt, font=f_cond)
    d.text((inner_r - (db[2] - db[0]), pad + 94), desc_txt, font=f_cond, fill=text_main)

    hi_lo = f"{_fmt_temp(weather.get('high_c', temp_c), t_unit)} / {_fmt_temp(weather.get('low_c', temp_c), t_unit)} · {_fmt_wind(float(weather.get('wind_ms', 0)), w_unit)}"
    hb = d.textbbox((0, 0), hi_lo, font=f_xs)
    d.text((inner_r - (hb[2] - hb[0]), pad + 128), hi_lo, font=f_xs, fill=text_sub)

    # Subtle divider line
    div_y = pad + 174
    d.line([(inner_l, div_y), (inner_r, div_y)], fill=(255, 255, 255, 36), width=2)

    # Bottom 6-column Hourly Forecast Strip
    hourly = weather.get("hourly", [])[:6]
    if hourly:
        col_w = (inner_r - inner_l) // len(hourly)
        for idx, h_item in enumerate(hourly):
            hx = inner_l + idx * col_w + col_w // 2
            lb = d.textbbox((0, 0), h_item["label"], font=f_xs)
            d.text((hx - (lb[2] - lb[0]) // 2, div_y + 14), h_item["label"], font=f_xs, fill=text_sub)
            _draw_weather_icon(d, hx, div_y + 72, 24, h_item["cond"], h_item["icon"])
            ht = _fmt_temp(h_item["temp_c"], t_unit)
            htb = d.textbbox((0, 0), ht, font=f_cond)
            d.text((hx - (htb[2] - htb[0]) // 2, div_y + 110), ht, font=f_cond, fill=text_main)

    return canvas.resize((W_log, H_log), Image.Resampling.LANCZOS), hotspots


class LiquidWeatherWidget:
    """Floating & Live-on-Wallpaper Liquid Glass Windows Widget."""

    def __init__(self) -> None:
        self.state = load_widget_state()
        self.api_key = load_api_key()
        self.screen_w = user32.GetSystemMetrics(SM_CXSCREEN) or 1920
        self.screen_h = user32.GetSystemMetrics(SM_CYSCREEN) or 1080
        self.wallpaper = _get_desktop_wallpaper(self.screen_w, self.screen_h)

        self.weather: dict[str, Any] = {
            "label": self.state["city"],
            "temp_c": 0.0,
            "feels_c": 0.0,
            "high_c": 0.0,
            "low_c": 0.0,
            "humidity": 0,
            "wind_ms": 0.0,
            "cond": "Clear",
            "desc": "Loading...",
            "icon": "01d",
            "tz_sec": 0,
            "hourly": [],
            "daily": [],
            "updated": "",
        }
        self.hotspots: list[tuple[tuple[int, int, int, int], str]] = []
        self._drag_start: tuple[int, int, int, int] | None = None
        self._dragging = False

        self.root = tk.Tk()
        self.root.title("Atmosphere Widget")
        self.root.overrideredirect(True)

        if self.state.get("x") is None or self.state.get("y") is None:
            self.state["x"] = max(40, self.screen_w - 490)
            self.state["y"] = 48

        self.wx = int(self.state["x"])
        self.wy = int(self.state["y"])
        self.root.geometry(f"460x236+{self.wx}+{self.wy}")
        self.root.update_idletasks()
        self.hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

        self.root.bind("<ButtonPress-1>", self._on_press)
        self.root.bind("<B1-Motion>", self._on_drag)
        self.root.bind("<ButtonRelease-1>", self._on_release)
        self.root.bind("<Button-3>", self._on_right_click)

        self._apply_placement()
        self._redraw()
        if not self.api_key:
            self.root.after(200, self._prompt_api_key_if_missing)
        else:
            self._refresh_weather_async()
        self._schedule_timers()

    def _prompt_api_key_if_missing(self) -> None:
        entered = simpledialog.askstring(
            "OpenWeatherMap API Key",
            "Enter your free OpenWeatherMap API key (from openweathermap.org/api):",
            show="*",
            parent=self.root,
        )
        if entered and entered.strip():
            self.api_key = entered.strip()
            save_api_key(self.api_key)
            self._refresh_weather_async()

    def _apply_placement(self) -> None:
        mode = self.state.get("placement", "wallpaper")
        progman = user32.FindWindowW("Progman", None)

        if mode == "wallpaper" and progman:
            user32.SetParent(self.hwnd, progman)
            user32.SetWindowPos(self.hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        else:
            user32.SetParent(self.hwnd, 0)
            z_insert = HWND_TOPMOST if mode == "floating" else HWND_BOTTOM
            user32.SetWindowPos(self.hwnd, z_insert, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _push_layered_bitmap(self, img: Image.Image) -> None:
        w, h = img.size
        arr = np.array(img, dtype=np.uint16)
        arr[..., :3] = (arr[..., :3] * arr[..., 3:4]) // 255
        raw = arr[..., [2, 1, 0, 3]].astype(np.uint8).tobytes()

        hdc_screen = user32.GetDC(0)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if hbmp:
            ctypes.memmove(bits, raw, len(raw))
            old = gdi32.SelectObject(hdc_mem, hbmp)
            pt_dst = POINT(self.wx, self.wy)
            sz = SIZE(w, h)
            pt_src = POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            user32.UpdateLayeredWindow(
                self.hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(sz),
                hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA
            )
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)

    def _redraw(self) -> None:
        img, self.hotspots = render_widget_image(self.weather, self.state, self.wallpaper, self.wx, self.wy)
        self._push_layered_bitmap(img)

    def _refresh_weather_async(self) -> None:
        city = self.state.get("city", "Surat")
        key = self.api_key or load_api_key()

        def worker() -> None:
            data = fetch_widget_weather(city, key)
            if "error" not in data:
                self.weather = data
                self.root.after(0, self._redraw)
            else:
                self.weather["desc"] = data["error"][:28]
                self.root.after(0, self._redraw)

        threading.Thread(target=worker, daemon=True).start()

    def _schedule_timers(self) -> None:
        # Refresh weather every 5 minutes
        self.root.after(300_000, self._periodic_weather)
        # Update clock / keep Z-order tidy every 15 seconds
        self.root.after(15_000, self._periodic_tick)

    def _periodic_weather(self) -> None:
        self._refresh_weather_async()
        self.root.after(300_000, self._periodic_weather)

    def _periodic_tick(self) -> None:
        if self.state.get("skin") == "hud":
            self._redraw()
        if self.state.get("placement") == "bottom":
            user32.SetWindowPos(self.hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        self.root.after(15_000, self._periodic_tick)

    def _on_press(self, event: tk.Event) -> None:
        self._drag_start = (event.x_root, event.y_root, self.wx, self.wy)
        self._dragging = False

    def _on_drag(self, event: tk.Event) -> None:
        if not self._drag_start:
            return
        sx, sy, ox, oy = self._drag_start
        dx = event.x_root - sx
        dy = event.y_root - sy
        if abs(dx) > 4 or abs(dy) > 4:
            self._dragging = True
        if self._dragging:
            self.wx = max(-40, min(self.screen_w - 60, ox + dx))
            self.wy = max(0, min(self.screen_h - 60, oy + dy))
            self._redraw()

    def _on_release(self, event: tk.Event) -> None:
        if self._dragging:
            self.state["x"] = self.wx
            self.state["y"] = self.wy
            save_widget_state(self.state)
            self._dragging = False
            self._drag_start = None
            return

        self._drag_start = None
        lx = event.x_root - self.wx
        ly = event.y_root - self.wy
        for (x0, y0, x1, y1), action in self.hotspots:
            if x0 <= lx <= x1 and y0 <= ly <= y1:
                self._handle_action(action)
                return

    def _handle_action(self, action: str) -> None:
        if action == "refresh":
            self._refresh_weather_async()
        elif action == "toggle_unit":
            self.state["temp_unit"] = "°F" if self.state.get("temp_unit") == "°C" else "°C"
            save_widget_state(self.state)
            self._redraw()
        elif action == "collapse":
            if self.state.get("skin") in ("card", "hud"):
                self.state["expanded_skin"] = self.state["skin"]
            self.state["skin"] = "dot"
            save_widget_state(self.state)
            self._redraw()
        elif action == "expand":
            self.state["skin"] = self.state.get("expanded_skin", "card")
            save_widget_state(self.state)
            self._redraw()
        elif action == "cycle_skin":
            order = ["card", "hud", "pill", "dot"]
            cur = self.state.get("skin", "card")
            nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "card"
            if nxt in ("card", "hud"):
                self.state["expanded_skin"] = nxt
            self.state["skin"] = nxt
            save_widget_state(self.state)
            self._redraw()

    def _set_skin(self, skin: str) -> None:
        if skin in ("card", "hud"):
            self.state["expanded_skin"] = skin
        self.state["skin"] = skin
        save_widget_state(self.state)
        self._redraw()

    def _set_placement(self, placement: str) -> None:
        self.state["placement"] = placement
        save_widget_state(self.state)
        self._apply_placement()
        self._redraw()

    def _set_frost(self, frost: str) -> None:
        self.state["frost"] = frost
        save_widget_state(self.state)
        self._redraw()

    def _set_city(self, city: str) -> None:
        self.state["city"] = city
        if city not in self.state.get("pinned_cities", []):
            self.state.setdefault("pinned_cities", []).append(city)
        save_widget_state(self.state)
        self._refresh_weather_async()

    def _prompt_city(self) -> None:
        city = simpledialog.askstring("Switch City", "Enter city name:", parent=self.root)
        if city and city.strip():
            self._set_city(city.strip())

    def _open_dashboard(self) -> None:
        py = BASE_DIR / "myenv" / "Scripts" / "python.exe"
        app = BASE_DIR / "app.py"
        if py.exists() and app.exists():
            subprocess.Popen([str(py), "-m", "streamlit", "run", str(app)], cwd=str(BASE_DIR))

    def _on_right_click(self, event: tk.Event) -> None:
        menu = tk.Menu(self.root, tearoff=0)

        city_menu = tk.Menu(menu, tearoff=0)
        for c in self.state.get("pinned_cities", []):
            city_menu.add_command(label=f"{'✓ ' if c == self.state['city'] else ''}{c}", command=lambda x=c: self._set_city(x))
        city_menu.add_separator()
        city_menu.add_command(label="Search New City...", command=self._prompt_city)
        menu.add_cascade(label=f"City ({self.state['city']})", menu=city_menu)

        skin_menu = tk.Menu(menu, tearoff=0)
        for k, lbl in [("card", "Liquid Glass Card"), ("hud", "Wallpaper Vertical HUD"), ("pill", "Compact Glass Pill"), ("dot", "GPT Floating Dot")]:
            skin_menu.add_command(label=f"{'✓ ' if self.state['skin'] == k else ''}{lbl}", command=lambda s=k: self._set_skin(s))
        menu.add_cascade(label="Widget Style", menu=skin_menu)

        place_menu = tk.Menu(menu, tearoff=0)
        for k, lbl in [("wallpaper", "Live on Wallpaper (Win+D safe)"), ("floating", "Floating Always on Top"), ("bottom", "Desktop Bottom Layer")]:
            place_menu.add_command(label=f"{'✓ ' if self.state['placement'] == k else ''}{lbl}", command=lambda p=k: self._set_placement(p))
        menu.add_cascade(label="Desktop Layer", menu=place_menu)

        frost_menu = tk.Menu(menu, tearoff=0)
        for k, lbl in [("balanced", "Balanced Liquid Glass"), ("light", "Bright Frost Glass"), ("midnight", "Deep Obsidian Glass")]:
            frost_menu.add_command(label=f"{'✓ ' if self.state['frost'] == k else ''}{lbl}", command=lambda f=k: self._set_frost(f))
        menu.add_cascade(label="Glass Material", menu=frost_menu)

        menu.add_separator()
        menu.add_command(label=f"Switch to {'°F' if self.state['temp_unit'] == '°C' else '°C'}", command=lambda: self._handle_action("toggle_unit"))
        menu.add_command(label="Refresh Weather", command=self._refresh_weather_async)
        menu.add_command(label="Open Full v2 Dashboard", command=self._open_dashboard)
        menu.add_separator()
        menu.add_command(label="Quit Widget", command=self.root.destroy)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    LiquidWeatherWidget().run()
