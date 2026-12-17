"""Interactive 3D Three.js atmospheric hero and animated Meteocons forecast strip."""

from __future__ import annotations

import html
import json
from typing import Any

import pandas as pd
import streamlit as st

from weather_api import (
    AQI_LABELS,
    compute_dew_point_c,
    convert_temp,
    convert_wind,
    degrees_to_compass,
    format_coords,
    format_local_dt,
    get_meteocon_url,
)


def _compute_solar_state(current_ts: int, sunrise_ts: int, sunset_ts: int) -> dict[str, Any]:
    """Compute day/night phase, twilight factor, and normalized solar progress."""
    if sunset_ts <= sunrise_ts:
        return {"is_day": True, "progress": 0.5, "phase": "day"}

    if sunrise_ts <= current_ts <= sunset_ts:
        progress = (current_ts - sunrise_ts) / (sunset_ts - sunrise_ts)
        if progress < 0.14:
            phase = "dawn"
        elif progress > 0.86:
            phase = "sunset"
        else:
            phase = "day"
        return {"is_day": True, "progress": max(0.0, min(1.0, progress)), "phase": phase}

    return {"is_day": False, "progress": 0.0 if current_ts < sunrise_ts else 1.0, "phase": "night"}


def _pick_accent_colors(temp_c: float, condition: str, is_day: bool) -> tuple[str, str]:
    """Return reactive HUD accent hex and glow rgba string."""
    if condition in ("Thunderstorm", "Tornado", "Squall"):
        return "#a78bfa", "rgba(167, 139, 250, 0.34)"
    if condition in ("Rain", "Drizzle"):
        return "#38bdf8", "rgba(56, 189, 248, 0.30)"
    if condition == "Snow":
        return "#bae6fd", "rgba(186, 230, 253, 0.30)"
    if not is_day:
        return "#60a5fa", "rgba(96, 165, 250, 0.28)"
    if temp_c >= 32:
        return "#fb923c", "rgba(251, 146, 60, 0.32)"
    if temp_c >= 22:
        return "#fbbf24", "rgba(251, 191, 36, 0.28)"
    return "#38bdf8", "rgba(56, 189, 248, 0.28)"


def render_3d_weather_hero(
    current: dict[str, Any],
    temp_unit: str,
    wind_unit: str,
    aqi_value: int | None = None,
    uv_value: float | None = None,
    elevation_m: float | None = None,
) -> None:
    """Render an interactive Three.js 3D atmospheric weather hero with Glassmorphism HUD."""
    main = current.get("main", {})
    wind = current.get("wind", {})
    sys_info = current.get("sys", {})
    coord = current.get("coord", {})
    weather = (current.get("weather") or [{}])[0]

    tz_offset = int(current.get("timezone", 0))
    now_ts = int(current.get("dt", 0))
    sunrise_ts = int(sys_info.get("sunrise", now_ts))
    sunset_ts = int(sys_info.get("sunset", now_ts))

    local_now = format_local_dt(now_ts, tz_offset)
    sunrise_dt = format_local_dt(sunrise_ts, tz_offset)
    sunset_dt = format_local_dt(sunset_ts, tz_offset)
    daylight_sec = max(0, sunset_ts - sunrise_ts)
    daylight_str = f"{daylight_sec // 3600}h {(daylight_sec % 3600) // 60:02d}m"

    solar = _compute_solar_state(now_ts, sunrise_ts, sunset_ts)
    condition = str(weather.get("main", "Clear"))
    weather_id = weather.get("id")
    icon_code = str(weather.get("icon", "01d" if solar["is_day"] else "01n"))
    desc = str(weather.get("description", condition)).title()
    icon_url = get_meteocon_url(condition, weather_id, icon_code)

    temp_c = float(main.get("temp", 0.0))
    feels_c = float(main.get("feels_like", temp_c))
    tmin_c = float(main.get("temp_min", temp_c))
    tmax_c = float(main.get("temp_max", temp_c))
    humidity = int(main.get("humidity", 0))
    pressure = int(main.get("pressure", 1013))
    visibility_km = round(float(current.get("visibility", 10000)) / 1000.0, 1)
    wind_ms = float(wind.get("speed", 0.0))
    wind_deg = float(wind.get("deg", 0))
    clouds_pct = int(current.get("clouds", {}).get("all", 0))
    dew_c = compute_dew_point_c(temp_c, humidity)

    city_name = str(current.get("name", "Unknown"))
    country = str(sys_info.get("country", ""))
    lat = float(coord.get("lat", 0.0))
    lon = float(coord.get("lon", 0.0))

    temp_disp = convert_temp(temp_c, temp_unit)
    feels_disp = convert_temp(feels_c, temp_unit)
    tmin_disp = convert_temp(tmin_c, temp_unit)
    tmax_disp = convert_temp(tmax_c, temp_unit)
    dew_disp = convert_temp(dew_c, temp_unit)
    wind_disp = convert_wind(wind_ms, wind_unit)
    compass = degrees_to_compass(wind_deg)
    accent_hex, accent_glow = _pick_accent_colors(temp_c, condition, solar["is_day"])

    aqi_badge = "—"
    if aqi_value is not None:
        aqi_name = AQI_LABELS.get(aqi_value, ("—",))[0]
        aqi_badge = f"{aqi_value}/5 · {aqi_name}"
    uv_badge = f"{uv_value:.1f}" if uv_value is not None else "—"
    elev_badge = f" · Elev {int(round(elevation_m))}m" if elevation_m is not None else ""

    # Compute SVG solar arc dot coordinates along quadratic Bezier M 16 58 Q 110 4 204 58
    t = solar["progress"] if solar["is_day"] else (0.0 if now_ts < sunrise_ts else 1.0)
    sun_x = (1 - t) ** 2 * 16 + 2 * (1 - t) * t * 110 + t**2 * 204
    sun_y = (1 - t) ** 2 * 58 + 2 * (1 - t) * t * 4 + t**2 * 58

    scene_cfg = json.dumps(
        {
            "condition": condition,
            "phase": solar["phase"],
            "isDay": solar["is_day"],
            "solarProgress": solar["progress"],
            "clouds": clouds_pct,
            "windMs": wind_ms,
            "windDeg": wind_deg,
            "tempC": temp_c,
        }
    )

    safe_city = html.escape(f"{city_name}, {country}" if country else city_name)
    safe_coord = html.escape(f"{format_coords(lat, lon)}{elev_badge}")
    safe_time = html.escape(local_now.strftime("%a, %d %b · %I:%M %p"))
    safe_desc = html.escape(desc)
    safe_icon = html.escape(icon_url)
    phase_label = {
        "day": "Daylight",
        "dawn": "Sunrise Window",
        "sunset": "Golden Hour",
        "night": "Night Sky",
    }[solar["phase"]]

    hero_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet" />
<style>
  :root {{
    --accent: {accent_hex};
    --accent-glow: {accent_glow};
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%;
    height: 100%;
    overflow: hidden;
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    background: transparent;
    color: #f8fafc;
  }}
  .hero-shell {{
    position: relative;
    width: 100%;
    height: 410px;
    border-radius: 22px;
    overflow: hidden;
    border: 1px solid rgba(255, 255, 255, 0.22);
    box-shadow:
      0 22px 55px rgba(2, 6, 23, 0.42),
      0 0 36px var(--accent-glow),
      inset 0 1px 0 rgba(255, 255, 255, 0.24);
    background: linear-gradient(145deg, #071329 0%, #173668 55%, #0c172c 100%);
    user-select: none;
    cursor: grab;
  }}
  .hero-shell:active {{ cursor: grabbing; }}
  #bg-canvas {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    display: block;
    z-index: 1;
  }}
  .vignette {{
    position: absolute;
    inset: 0;
    background:
      radial-gradient(circle at 80% 18%, var(--accent-glow) 0%, transparent 45%),
      linear-gradient(180deg, rgba(6, 12, 26, 0.24) 0%, rgba(6, 12, 26, 0.14) 50%, rgba(6, 12, 26, 0.68) 100%);
    pointer-events: none;
    z-index: 2;
  }}
  .hud {{
    position: relative;
    z-index: 3;
    height: 100%;
    padding: 22px 26px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    pointer-events: none;
  }}
  .top-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .loc-group {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .glass-pill {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 6px 13px;
    border-radius: 999px;
    background: rgba(10, 17, 34, 0.48);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(255, 255, 255, 0.2);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.15);
    font-size: 12.5px;
    font-weight: 600;
    letter-spacing: 0.01em;
    color: #f8fafc;
  }}
  .live-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 0 10px var(--accent);
    animation: pulseDot 2.2s ease-in-out infinite;
  }}
  @keyframes pulseDot {{
    0%, 100% {{ transform: scale(1); opacity: 1; }}
    50% {{ transform: scale(1.35); opacity: 0.65; }}
  }}
  .hud-btn {{
    pointer-events: auto;
    cursor: pointer;
    background: rgba(15, 23, 42, 0.52);
    color: #f8fafc;
    border: 1px solid rgba(255, 255, 255, 0.24);
    border-radius: 999px;
    padding: 6px 12px;
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
    backdrop-filter: blur(14px);
    transition: transform 0.15s ease, background 0.15s ease, border-color 0.15s ease;
  }}
  .hud-btn:hover {{
    background: rgba(30, 41, 59, 0.72);
    border-color: var(--accent);
    transform: translateY(-1px);
  }}
  .hud-btn.active {{
    border-color: var(--accent);
    box-shadow: 0 0 14px var(--accent-glow);
  }}
  .mono {{ font-family: 'JetBrains Mono', monospace; font-size: 11.5px; opacity: 0.92; }}
  .mid-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    flex-wrap: wrap;
  }}
  .temp-hero {{
    display: flex;
    align-items: center;
    gap: 18px;
  }}
  .meteocon {{
    width: 106px;
    height: 106px;
    filter: drop-shadow(0 12px 26px rgba(0, 0, 0, 0.42));
    animation: floatY 4.5s ease-in-out infinite;
  }}
  @keyframes floatY {{
    0%, 100% {{ transform: translateY(0px) scale(1); }}
    50% {{ transform: translateY(-6px) scale(1.03); }}
  }}
  .temp-value {{
    font-size: clamp(48px, 5.4vw, 72px);
    font-weight: 800;
    line-height: 0.95;
    letter-spacing: -0.035em;
    background: linear-gradient(180deg, #ffffff 30%, rgba(226, 232, 240, 0.85) 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 6px 24px rgba(2, 6, 23, 0.55));
  }}
  .cond-title {{
    margin-top: 8px;
    font-size: 17px;
    font-weight: 700;
    color: rgba(248, 250, 252, 0.98);
  }}
  .cond-sub {{
    margin-top: 4px;
    font-size: 13px;
    color: rgba(226, 232, 240, 0.88);
  }}
  .solar-card {{
    padding: 13px 17px;
    border-radius: 18px;
    background: rgba(10, 17, 34, 0.50);
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    border: 1px solid rgba(255, 255, 255, 0.2);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16);
    min-width: 252px;
  }}
  .solar-head {{
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    font-weight: 600;
    color: rgba(226, 232, 240, 0.88);
    margin-bottom: 4px;
  }}
  .solar-times {{
    display: flex;
    justify-content: space-between;
    font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px;
    color: #f8fafc;
    margin-top: 2px;
  }}
  .stats-grid {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 10px;
  }}
  .stat-tile {{
    pointer-events: auto;
    padding: 11px 13px;
    border-radius: 15px;
    background: rgba(10, 17, 34, 0.52);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(255, 255, 255, 0.17);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14);
    transition: transform 0.18s ease, border-color 0.18s ease;
  }}
  .stat-tile:hover {{
    transform: translateY(-2px);
    border-color: var(--accent);
  }}
  .stat-label {{
    font-size: 10.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: rgba(203, 213, 225, 0.84);
  }}
  .stat-val {{
    margin-top: 4px;
    font-size: 14.5px;
    font-weight: 700;
    color: #ffffff;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  @media (max-width: 820px) {{
    .hero-shell {{ height: auto; min-height: 410px; }}
    .stats-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .solar-card {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="hero-shell" id="hero-shell">
  <canvas id="bg-canvas"></canvas>
  <div class="vignette"></div>
  <div class="hud">
    <div class="top-row">
      <div class="loc-group">
        <span class="glass-pill"><span class="live-dot"></span> 📍 {safe_city}</span>
        <span class="glass-pill mono">{safe_coord}</span>
      </div>
      <div class="loc-group">
        <span class="glass-pill">{safe_time} · {phase_label}</span>
        <button class="hud-btn active" id="orbit-btn" type="button" title="Toggle smooth 3D camera orbit">3D Orbit: On</button>
        <button class="hud-btn" id="reset-btn" type="button" title="Reset 3D camera angle">Reset</button>
      </div>
    </div>

    <div class="mid-row">
      <div class="temp-hero">
        <img class="meteocon" src="{safe_icon}" alt="{safe_desc}" />
        <div>
          <div class="temp-value">{temp_disp}{temp_unit}</div>
          <div class="cond-title">{safe_desc}</div>
          <div class="cond-sub">Feels like {feels_disp}{temp_unit} &nbsp;·&nbsp; ↑ {tmax_disp}{temp_unit} / ↓ {tmin_disp}{temp_unit}</div>
        </div>
      </div>

      <div class="solar-card">
        <div class="solar-head">
          <span>Solar Path</span>
          <span>Daylight {daylight_str}</span>
        </div>
        <svg viewBox="0 0 220 68" width="220" height="68" aria-label="Sun position arc">
          <defs>
            <linearGradient id="arcGrad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="#f59e0b" stop-opacity="0.7" />
              <stop offset="50%" stop-color="#fde047" stop-opacity="1" />
              <stop offset="100%" stop-color="#fb7185" stop-opacity="0.75" />
            </linearGradient>
          </defs>
          <line x1="8" y1="58" x2="212" y2="58" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="3 3" />
          <path d="M 16 58 Q 110 4 204 58" fill="none" stroke="url(#arcGrad)" stroke-width="2.7" stroke-linecap="round" />
          <circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="10" fill="rgba(253,224,71,0.3)" />
          <circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="5.2" fill="{"#fde047" if solar["is_day"] else "#94a3b8"}" stroke="#ffffff" stroke-width="1.6" />
        </svg>
        <div class="solar-times">
          <span>🌅 {sunrise_dt.strftime("%H:%M")}</span>
          <span>🌇 {sunset_dt.strftime("%H:%M")}</span>
        </div>
      </div>
    </div>

    <div class="stats-grid">
      <div class="stat-tile">
        <div class="stat-label">Humidity</div>
        <div class="stat-val">{humidity}% · Dew {dew_disp}{temp_unit}</div>
      </div>
      <div class="stat-tile">
        <div class="stat-label">Wind</div>
        <div class="stat-val">{wind_disp} {wind_unit} · {compass}</div>
      </div>
      <div class="stat-tile">
        <div class="stat-label">Pressure</div>
        <div class="stat-val">{pressure} hPa</div>
      </div>
      <div class="stat-tile">
        <div class="stat-label">Visibility</div>
        <div class="stat-val">{visibility_km} km</div>
      </div>
      <div class="stat-tile">
        <div class="stat-label">UV Index</div>
        <div class="stat-val">{uv_badge}</div>
      </div>
      <div class="stat-tile">
        <div class="stat-label">Air Quality</div>
        <div class="stat-val">{aqi_badge}</div>
      </div>
    </div>
  </div>
</div>

<script src="https://cdn.jsdelivr.net/npm/three@0.149.0/build/three.min.js"></script>
<script>
(function () {{
  const CFG = {scene_cfg};
  const shell = document.getElementById('hero-shell');
  const canvas = document.getElementById('bg-canvas');
  const orbitBtn = document.getElementById('orbit-btn');
  const resetBtn = document.getElementById('reset-btn');

  const palettes = {{
    day:    {{ top: 0x0a3d8f, bottom: 0x4ca9f5, terrain: 0x0d2b57 }},
    dawn:   {{ top: 0x1a225c, bottom: 0xf08556, terrain: 0x261d45 }},
    sunset: {{ top: 0x1d1752, bottom: 0xe66345, terrain: 0x24173c }},
    night:  {{ top: 0x030612, bottom: 0x12234a, terrain: 0x071024 }},
    storm:  {{ top: 0x090d1c, bottom: 0x25324e, terrain: 0x0e1424 }},
    fog:    {{ top: 0x334155, bottom: 0x7c8ea1, terrain: 0x293545 }},
  }};

  const cond = CFG.condition;
  const isStorm = cond === 'Thunderstorm' || cond === 'Tornado' || cond === 'Squall';
  const isRain = cond === 'Rain' || cond === 'Drizzle' || isStorm;
  const isSnow = cond === 'Snow';
  const isFog = ['Mist', 'Fog', 'Haze', 'Smoke', 'Dust', 'Sand', 'Ash'].includes(cond);
  let pal = palettes[CFG.phase] || palettes.day;
  if (isStorm) pal = palettes.storm;
  else if (isFog && CFG.isDay) pal = palettes.fog;

  function makeGlowTexture(innerColor, outerColor) {{
    const c = document.createElement('canvas');
    c.width = 64;
    c.height = 64;
    const ctx = c.getContext('2d');
    const g = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
    g.addColorStop(0, innerColor);
    g.addColorStop(0.45, outerColor);
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 64, 64);
    const tex = new THREE.CanvasTexture(c);
    return tex;
  }}

  function startCanvas2DFallback() {{
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    let w = 0, h = 0;
    function resize() {{
      w = canvas.width = shell.clientWidth;
      h = canvas.height = shell.clientHeight;
    }}
    resize();
    window.addEventListener('resize', resize);

    const particles = Array.from({{ length: 140 }}, () => ({{
      x: Math.random() * 1200,
      y: Math.random() * 420,
      vx: isRain ? -1.8 - CFG.windMs * 0.2 : (Math.random() - 0.5) * 0.8,
      vy: isRain ? 10 + Math.random() * 6 : isSnow ? 1.2 + Math.random() : 0.2,
      r: isRain ? 1.5 : 1.5 + Math.random() * 2.5,
    }}));

    function frame() {{
      if (!document.hidden) {{
        const grad = ctx.createLinearGradient(0, 0, 0, h);
        grad.addColorStop(0, '#' + pal.top.toString(16).padStart(6, '0'));
        grad.addColorStop(1, '#' + pal.bottom.toString(16).padStart(6, '0'));
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, w, h);

        ctx.fillStyle = isRain ? 'rgba(186,230,253,0.55)' : 'rgba(255,255,255,0.65)';
        for (const p of particles) {{
          p.x = (p.x + p.vx + w) % w;
          p.y = (p.y + p.vy + h) % h;
          ctx.beginPath();
          if (isRain) {{
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(p.x + p.vx * 1.4, p.y + 13);
            ctx.strokeStyle = 'rgba(186,230,253,0.52)';
            ctx.stroke();
          }} else {{
            ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
            ctx.fill();
          }}
        }}
      }}
      requestAnimationFrame(frame);
    }}
    frame();
  }}

  if (typeof THREE === 'undefined') {{
    startCanvas2DFallback();
    return;
  }}

  let renderer;
  try {{
    renderer = new THREE.WebGLRenderer({{ canvas, antialias: true, alpha: true }});
  }} catch (e) {{
    startCanvas2DFallback();
    return;
  }}

  const scene = new THREE.Scene();
  if (isFog) {{
    scene.fog = new THREE.FogExp2(pal.bottom, 0.011);
  }} else {{
    scene.fog = new THREE.FogExp2(pal.bottom, 0.0032);
  }}

  const camera = new THREE.PerspectiveCamera(50, shell.clientWidth / shell.clientHeight, 0.5, 1000);
  camera.position.set(0, 4, 48);

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(shell.clientWidth, shell.clientHeight, false);

  // 1. Sky Dome Shader
  const skyGeo = new THREE.SphereGeometry(340, 32, 24);
  const skyMat = new THREE.ShaderMaterial({{
    uniforms: {{
      topColor: {{ value: new THREE.Color(pal.top) }},
      bottomColor: {{ value: new THREE.Color(pal.bottom) }},
      flash: {{ value: 0.0 }},
    }},
    vertexShader: `
      varying vec3 vPos;
      void main() {{
        vPos = position;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }}
    `,
    fragmentShader: `
      uniform vec3 topColor;
      uniform vec3 bottomColor;
      uniform float flash;
      varying vec3 vPos;
      void main() {{
        float h = clamp(normalize(vPos).y * 0.9 + 0.32, 0.0, 1.0);
        vec3 col = mix(bottomColor, topColor, pow(h, 0.68));
        col = mix(col, vec3(0.90, 0.96, 1.0), flash);
        gl_FragColor = vec4(col, 1.0);
      }}
    `,
    side: THREE.BackSide,
    depthWrite: false,
  }});
  scene.add(new THREE.Mesh(skyGeo, skyMat));

  // Lighting
  const ambient = new THREE.AmbientLight(CFG.isDay ? 0xe0f2fe : 0x64748b, CFG.isDay ? 0.9 : 0.72);
  scene.add(ambient);

  const keyLight = new THREE.DirectionalLight(
    CFG.phase === 'dawn' || CFG.phase === 'sunset' ? 0xfdba74 : (CFG.isDay ? 0xfffbeb : 0x93c5fd),
    CFG.isDay ? 1.35 : 0.85
  );
  keyLight.position.set(30, 40, 28);
  scene.add(keyLight);

  const lightningLight = new THREE.PointLight(0xe0f2fe, 0, 260);
  lightningLight.position.set(8, 30, -10);
  scene.add(lightningLight);

  // 2. 3D Low-Poly Terrain Ridge + Atmospheric Grid Horizon
  const terrainGeo = new THREE.PlaneGeometry(180, 110, 42, 26);
  terrainGeo.rotateX(-Math.PI / 2);
  const tPos = terrainGeo.attributes.position;
  for (let i = 0; i < tPos.count; i++) {{
    const x = tPos.getX(i);
    const z = tPos.getZ(i);
    const ridge = Math.sin(x * 0.09) * Math.cos(z * 0.08) * 3.8
                + Math.sin(x * 0.21 + 1.2) * 1.4
                + (z < -12 ? Math.abs(z + 12) * 0.16 : 0);
    tPos.setY(i, ridge - 14.5);
  }}
  terrainGeo.computeVertexNormals();
  const terrainMesh = new THREE.Mesh(
    terrainGeo,
    new THREE.MeshStandardMaterial({{
      color: pal.terrain,
      roughness: 0.85,
      metalness: 0.18,
      flatShading: true,
      transparent: true,
      opacity: 0.92,
    }})
  );
  terrainMesh.position.set(0, 0, -24);
  scene.add(terrainMesh);

  const wireMesh = new THREE.Mesh(
    terrainGeo,
    new THREE.MeshBasicMaterial({{
      color: CFG.isDay ? 0x93c5fd : 0x38bdf8,
      wireframe: true,
      transparent: true,
      opacity: 0.11,
    }})
  );
  wireMesh.position.set(0, 0.08, -24);
  scene.add(wireMesh);

  // 3. Celestial Body (3D Sun with pulse rings or 3D Moon)
  const celestialGroup = new THREE.Group();
  const arcAngle = CFG.isDay ? (CFG.solarProgress * Math.PI) : Math.PI * 0.68;
  const cx = -Math.cos(arcAngle) * 34;
  const cy = Math.sin(arcAngle) * 18 + 4;
  celestialGroup.position.set(cx, cy, -42);

  let sunRing1 = null, sunRing2 = null;
  if (CFG.isDay && !isStorm) {{
    const sunOrb = new THREE.Mesh(
      new THREE.SphereGeometry(4.6, 32, 32),
      new THREE.MeshBasicMaterial({{ color: CFG.phase === 'day' ? 0xfef08a : 0xfdba74 }})
    );
    const halo = new THREE.Mesh(
      new THREE.SphereGeometry(8.5, 32, 32),
      new THREE.MeshBasicMaterial({{ color: 0xfde047, transparent: true, opacity: 0.22 }})
    );
    sunRing1 = new THREE.Mesh(
      new THREE.TorusGeometry(6.8, 0.11, 10, 64),
      new THREE.MeshBasicMaterial({{ color: 0xfef08a, transparent: true, opacity: 0.42 }})
    );
    sunRing2 = new THREE.Mesh(
      new THREE.TorusGeometry(9.2, 0.07, 10, 64),
      new THREE.MeshBasicMaterial({{ color: 0xfbbf24, transparent: true, opacity: 0.24 }})
    );
    sunRing2.rotation.x = 0.6;
    celestialGroup.add(sunOrb, halo, sunRing1, sunRing2);
  }} else if (!CFG.isDay) {{
    const moonOrb = new THREE.Mesh(
      new THREE.SphereGeometry(3.7, 32, 32),
      new THREE.MeshStandardMaterial({{
        color: 0xf1f5f9,
        roughness: 0.85,
        emissive: 0x3b82f6,
        emissiveIntensity: 0.28,
      }})
    );
    const moonGlow = new THREE.Mesh(
      new THREE.SphereGeometry(6.8, 32, 32),
      new THREE.MeshBasicMaterial({{ color: 0x93c5fd, transparent: true, opacity: 0.17 }})
    );
    celestialGroup.add(moonOrb, moonGlow);
  }}
  scene.add(celestialGroup);

  // 4. Soft Radial-Glow Starfield (night / twilight)
  let stars = null;
  if (!CFG.isDay || CFG.phase !== 'day') {{
    const starCount = CFG.isDay ? 380 : 1500;
    const starPos = new Float32Array(starCount * 3);
    for (let i = 0; i < starCount; i++) {{
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(Math.random() * 0.85 + 0.08);
      const r = 185 + Math.random() * 45;
      starPos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPos[i * 3 + 1] = r * Math.cos(phi);
      starPos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta) - 35;
    }}
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute('position', new THREE.BufferAttribute(starPos, 3));
    const starMat = new THREE.PointsMaterial({{
      map: makeGlowTexture('rgba(255,255,255,1)', 'rgba(191,219,254,0.35)'),
      size: CFG.isDay ? 1.8 : 2.6,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: CFG.isDay ? 0.42 : 0.95,
    }});
    stars = new THREE.Points(starGeo, starMat);
    scene.add(stars);
  }}

  // 5. Volumetric Soft 3D Clouds scaled by cloudiness & tinted by solar phase
  const cloudGroup = new THREE.Group();
  const cloudCount = Math.max(isStorm || isRain ? 11 : 3, Math.round((CFG.clouds / 100) * 18));
  const cloudTint = isStorm ? 0x475569 : (CFG.phase === 'dawn' || CFG.phase === 'sunset' ? 0xfed7aa : (CFG.isDay ? 0xf8fafc : 0x64748b));
  const cloudMat = new THREE.MeshStandardMaterial({{
    color: cloudTint,
    roughness: 0.94,
    metalness: 0.02,
    transparent: true,
    opacity: isStorm ? 0.86 : 0.78,
  }});
  const cloudList = [];
  const puffGeo = new THREE.SphereGeometry(2.5, 16, 12);

  for (let i = 0; i < cloudCount; i++) {{
    const cluster = new THREE.Group();
    const puffs = 5 + (i % 3);
    for (let j = 0; j < puffs; j++) {{
      const puff = new THREE.Mesh(puffGeo, cloudMat);
      puff.position.set((j - puffs / 2) * 2.2, Math.sin(j * 1.1) * 0.85, (Math.random() - 0.5) * 2.0);
      const s = 0.7 + Math.random() * 0.85;
      puff.scale.set(s * 1.35, s * 0.78, s * 0.95);
      cluster.add(puff);
    }}
    cluster.position.set(
      (Math.random() - 0.5) * 105,
      8 + Math.random() * 13,
      -10 - Math.random() * 32
    );
    cluster.userData.speed = 0.014 + (CFG.windMs * 0.0045) + Math.random() * 0.014;
    cloudGroup.add(cluster);
    cloudList.push(cluster);
  }}
  scene.add(cloudGroup);

  // 6. 3D Rain Line-Streaks OR Radial-Glow Snow/Mist/Motes
  let rainLines = null;
  let rainData = null;
  let particles = null;
  let particleMode = 'motes';
  const windSlant = Math.min(0.45, CFG.windMs * 0.035);

  if (isRain) {{
    particleMode = 'rain';
    const dropCount = isStorm ? 1800 : 1250;
    const positions = new Float32Array(dropCount * 6);
    rainData = new Float32Array(dropCount);
    for (let i = 0; i < dropCount; i++) {{
      const x = (Math.random() - 0.5) * 110;
      const y = Math.random() * 55 - 14;
      const z = (Math.random() - 0.5) * 65;
      const len = 1.6 + Math.random() * 1.3;
      rainData[i] = 0.78 + Math.random() * 0.45;
      const idx = i * 6;
      positions[idx] = x;
      positions[idx + 1] = y;
      positions[idx + 2] = z;
      positions[idx + 3] = x + windSlant * len;
      positions[idx + 4] = y + len;
      positions[idx + 5] = z;
    }}
    const rGeo = new THREE.BufferGeometry();
    rGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const rMat = new THREE.LineBasicMaterial({{
      color: 0xbae6fd,
      transparent: true,
      opacity: 0.56,
    }});
    rainLines = new THREE.LineSegments(rGeo, rMat);
    scene.add(rainLines);
  }} else {{
    let pCount = 220;
    if (isSnow) {{ particleMode = 'snow'; pCount = 1200; }}
    else if (isFog) {{ particleMode = 'fog'; pCount = 450; }}

    const pPos = new Float32Array(pCount * 3);
    for (let i = 0; i < pCount; i++) {{
      pPos[i * 3] = (Math.random() - 0.5) * 110;
      pPos[i * 3 + 1] = Math.random() * 52 - 14;
      pPos[i * 3 + 2] = (Math.random() - 0.5) * 65;
    }}
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute('position', new THREE.BufferAttribute(pPos, 3));
    const spriteTex = particleMode === 'snow'
      ? makeGlowTexture('rgba(255,255,255,1)', 'rgba(224,242,254,0.45)')
      : particleMode === 'fog'
      ? makeGlowTexture('rgba(226,232,240,0.42)', 'rgba(203,213,225,0.12)')
      : makeGlowTexture('rgba(254,243,199,0.95)', 'rgba(251,191,36,0.28)');

    const pMat = new THREE.PointsMaterial({{
      map: spriteTex,
      size: particleMode === 'snow' ? 1.45 : particleMode === 'fog' ? 4.8 : 0.95,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: particleMode === 'fog' ? 0.34 : particleMode === 'motes' ? 0.58 : 0.85,
    }});
    particles = new THREE.Points(pGeo, pMat);
    scene.add(particles);
  }}

  // Interactive Mouse Parallax, Drag Orbit & Auto-Orbit Toggle
  let autoOrbit = true;
  let targetRotX = 0, targetRotY = 0;
  let dragRotX = 0, dragRotY = 0;
  let isDragging = false, prevX = 0, prevY = 0;

  orbitBtn.addEventListener('click', (e) => {{
    e.stopPropagation();
    autoOrbit = !autoOrbit;
    orbitBtn.textContent = autoOrbit ? '3D Orbit: On' : '3D Orbit: Off';
    orbitBtn.classList.toggle('active', autoOrbit);
  }});
  resetBtn.addEventListener('click', (e) => {{
    e.stopPropagation();
    dragRotX = 0;
    dragRotY = 0;
  }});

  shell.addEventListener('pointerdown', (e) => {{
    if (e.target.closest('button')) return;
    isDragging = true;
    prevX = e.clientX;
    prevY = e.clientY;
  }});
  window.addEventListener('pointerup', () => {{ isDragging = false; }});
  shell.addEventListener('pointermove', (e) => {{
    const rect = shell.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    const ny = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    targetRotY = nx * 0.14;
    targetRotX = -ny * 0.08;
    if (isDragging) {{
      dragRotY += (e.clientX - prevX) * 0.0045;
      dragRotX = Math.max(-0.32, Math.min(0.32, dragRotX + (e.clientY - prevY) * 0.003));
      prevX = e.clientX;
      prevY = e.clientY;
    }}
  }});

  function onResize() {{
    const w = shell.clientWidth;
    const h = shell.clientHeight;
    if (!w || !h) return;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }}
  window.addEventListener('resize', onResize);

  let tick = 0;
  let nextLightning = 110;
  function animate() {{
    requestAnimationFrame(animate);
    if (document.hidden) return;
    tick += 1;

    const autoSway = autoOrbit && !isDragging ? Math.sin(tick * 0.006) * 0.14 : 0;
    const desiredX = Math.sin(dragRotY + targetRotY + autoSway) * 48;
    const desiredZ = Math.cos(dragRotY + targetRotY + autoSway) * 48;
    const desiredY = 4 + (dragRotX + targetRotX) * 16;
    camera.position.x += (desiredX - camera.position.x) * 0.06;
    camera.position.y += (desiredY - camera.position.y) * 0.06;
    camera.position.z += (desiredZ - camera.position.z) * 0.06;
    camera.lookAt(0, 2, -20);

    if (sunRing1 && sunRing2) {{
      sunRing1.rotation.z += 0.004;
      sunRing2.rotation.y += 0.0035;
    }}

    for (const c of cloudList) {{
      c.position.x += c.userData.speed;
      if (c.position.x > 62) c.position.x = -62;
    }}

    if (stars) {{
      stars.rotation.y += 0.00025;
    }}

    const windDrift = Math.min(0.38, CFG.windMs * 0.02);
    if (rainLines && rainData) {{
      const arr = rainLines.geometry.attributes.position.array;
      const count = rainData.length;
      for (let i = 0; i < count; i++) {{
        const idx = i * 6;
        const spd = rainData[i];
        arr[idx] -= windDrift * spd;
        arr[idx + 1] -= 0.85 * spd;
        arr[idx + 3] -= windDrift * spd;
        arr[idx + 4] -= 0.85 * spd;
        if (arr[idx + 4] < -15) {{
          const nx = (Math.random() - 0.5) * 110;
          const ny = 42;
          const len = 1.6 + Math.random() * 1.3;
          arr[idx] = nx;
          arr[idx + 1] = ny;
          arr[idx + 3] = nx + windSlant * len;
          arr[idx + 4] = ny + len;
        }}
      }}
      rainLines.geometry.attributes.position.needsUpdate = true;
    }} else if (particles) {{
      const pos = particles.geometry.attributes.position.array;
      const count = pos.length / 3;
      for (let i = 0; i < count; i++) {{
        const ix = i * 3;
        if (particleMode === 'snow') {{
          pos[ix] += Math.sin(tick * 0.02 + i) * 0.035 - windDrift * 0.3;
          pos[ix + 1] -= 0.11;
          if (pos[ix + 1] < -15) pos[ix + 1] = 38;
        }} else {{
          pos[ix] += 0.022 + windDrift * 0.25;
          pos[ix + 1] += Math.sin(tick * 0.015 + i) * 0.008;
          if (pos[ix] > 55) pos[ix] = -55;
        }}
      }}
      particles.geometry.attributes.position.needsUpdate = true;
    }}

    if (isStorm) {{
      nextLightning -= 1;
      if (nextLightning <= 0) {{
        skyMat.uniforms.flash.value = 0.78;
        lightningLight.intensity = 7.5;
        nextLightning = 95 + Math.floor(Math.random() * 180);
      }}
      skyMat.uniforms.flash.value *= 0.84;
      lightningLight.intensity *= 0.84;
    }}

    renderer.render(scene, camera);
  }}
  animate();
}})();
</script>
</body>
</html>"""

    st.iframe(
        hero_html,
        height=422,
        alt=f"Interactive 3D weather atmosphere for {city_name}: {desc}, {temp_disp}{temp_unit}",
    )


def render_5day_outlook_cards(daily_df: pd.DataFrame, temp_unit: str, wind_unit: str) -> None:
    """Render 5 equal-height animated Meteocons daily outlook cards."""
    if daily_df.empty:
        return

    with st.grid(5, gap="medium"):
        for row in daily_df.itertuples():
            with st.container(border=True, height="stretch"):
                with st.container(horizontal_alignment="center", gap="small"):
                    st.markdown(f"**{row.day_label}**")
                    st.image(str(row.icon_url), width=66, alt=f"{row.day_label}: {row.description}")
                    st.markdown(f"**{row.high}{temp_unit}** · {row.low}{temp_unit}")
                    st.caption(f"{row.description}")
                    st.caption(f":material/water_drop: {row.pop_pct}% · :material/air: {row.wind_speed} {wind_unit}")


def render_widget_studio_preview(
    current: dict[str, Any],
    hourly_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    temp_unit: str,
    wind_unit: str,
    skin: str = "card",
    frost: str = "balanced",
    aqi_value: int | None = None,
) -> None:
    """Render an interactive Liquid Glass & GPT-Dot desktop wallpaper preview in the browser."""
    main = current.get("main", {})
    wind = current.get("wind", {})
    sys_info = current.get("sys", {})
    weather = (current.get("weather") or [{}])[0]
    tz_offset = int(current.get("timezone", 0))
    now_local = format_local_dt(int(current.get("dt", 0)), tz_offset)

    temp_c = float(main.get("temp", 0.0))
    feels_c = float(main.get("feels_like", temp_c))
    temp_disp = round(convert_temp(temp_c, temp_unit))
    feels_disp = round(convert_temp(feels_c, temp_unit))
    humidity = int(main.get("humidity", 0))
    wind_disp = convert_wind(float(wind.get("speed", 0.0)), wind_unit)
    city_label = html.escape(f"{current.get('name', 'City')}, {sys_info.get('country', '')}".strip(", "))
    desc = html.escape(str(weather.get("description", "Clear")).title())
    icon_url = html.escape(get_meteocon_url(str(weather.get("main", "Clear")), weather.get("id"), str(weather.get("icon", "01d"))))
    aqi_txt = f"AQI {aqi_value}/5" if aqi_value else "AQI —"

    hourly_items = ""
    if not hourly_df.empty:
        for row in hourly_df.head(6).itertuples():
            h_icon = get_meteocon_url(str(row.condition), int(row.weather_id) if pd.notna(row.weather_id) else None, str(row.icon))
            t_lbl = html.escape(row.datetime.strftime("%I%p").lstrip("0"))
            hourly_items += (
                f'<div class="h-col"><span class="h-t">{t_lbl}</span>'
                f'<img src="{html.escape(h_icon)}" alt="{html.escape(str(row.description))}" />'
                f'<span class="h-v">{round(row.temp)}°</span></div>'
            )

    daily_items = ""
    if not daily_df.empty:
        for idx, row in enumerate(daily_df.head(4).itertuples()):
            d_lbl = "TODAY" if idx == 0 else html.escape(row.day_label.split()[0].upper())
            daily_items += (
                f'<div class="d-tile"><span class="d-k">{d_lbl}</span>'
                f'<img src="{html.escape(str(row.icon_url))}" alt="{html.escape(str(row.description))}" />'
                f'<span class="d-v">{round(row.high)}° / {round(row.low)}°</span></div>'
            )

    glass_styles = {
        "balanced": ("rgba(15, 23, 42, 0.44)", "rgba(255, 255, 255, 0.28)", "#f8fafc", "rgba(226, 232, 240, 0.8)"),
        "light": ("rgba(255, 255, 255, 0.42)", "rgba(255, 255, 255, 0.65)", "#0f172a", "#334155"),
        "midnight": ("rgba(6, 10, 24, 0.72)", "rgba(255, 255, 255, 0.2)", "#f8fafc", "rgba(203, 213, 225, 0.78)"),
    }
    bg_rgba, border_rgba, txt_main, txt_sub = glass_styles.get(frost, glass_styles["balanced"])

    preview_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700;800&display=swap" rel="stylesheet" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
    background: transparent;
  }}
  .desktop-wall {{
    position: relative;
    width: 100%;
    height: 465px;
    border-radius: 20px;
    overflow: hidden;
    background:
      radial-gradient(circle at 18% 22%, rgba(56, 189, 248, 0.55) 0%, transparent 45%),
      radial-gradient(circle at 82% 76%, rgba(168, 85, 247, 0.58) 0%, transparent 50%),
      radial-gradient(circle at 55% 42%, rgba(251, 146, 60, 0.32) 0%, transparent 46%),
      linear-gradient(135deg, #09132b 0%, #1d356b 48%, #2d1b54 100%);
    border: 1px solid rgba(255,255,255,0.16);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    user-select: none;
  }}
  .wall-badge {{
    position: absolute;
    top: 14px;
    left: 16px;
    padding: 5px 12px;
    border-radius: 999px;
    background: rgba(15, 23, 42, 0.45);
    backdrop-filter: blur(12px);
    border: 1px solid rgba(255,255,255,0.18);
    color: #e2e8f0;
    font-size: 11.5px;
    font-weight: 600;
  }}
  .glass {{
    background: {bg_rgba};
    backdrop-filter: blur(28px) saturate(180%);
    -webkit-backdrop-filter: blur(28px) saturate(180%);
    border: 1px solid {border_rgba};
    box-shadow:
      0 24px 60px rgba(2, 6, 23, 0.48),
      inset 0 1px 0 rgba(255, 255, 255, 0.42);
    color: {txt_main};
    transition: all 0.28s cubic-bezier(0.22, 1, 0.36, 1);
    cursor: grab;
  }}
  .glass:active {{ cursor: grabbing; }}
  .card-widget {{
    width: min(460px, 100%);
    border-radius: 24px;
    padding: 20px 24px;
  }}
  .card-top {{
    display: flex; justify-content: space-between; align-items: center; gap: 16px;
  }}
  .card-left {{ display: flex; align-items: center; gap: 14px; }}
  .card-left img {{ width: 68px; height: 68px; filter: drop-shadow(0 6px 14px rgba(0,0,0,0.3)); }}
  .city {{ font-size: 14px; font-weight: 700; opacity: 0.95; }}
  .big-t {{ font-size: 48px; font-weight: 800; line-height: 1; letter-spacing: -0.03em; }}
  .card-right {{ text-align: right; }}
  .sub {{ font-size: 12.5px; color: {txt_sub}; font-weight: 600; }}
  .cond {{ font-size: 15px; font-weight: 700; margin-top: 3px; }}
  .divider {{ height: 1px; background: rgba(255,255,255,0.18); margin: 14px 0 12px; }}
  .hourly-row {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; text-align: center; }}
  .h-col {{ display: flex; flex-direction: column; align-items: center; gap: 3px; }}
  .h-t {{ font-size: 11px; font-weight: 700; color: {txt_sub}; }}
  .h-col img {{ width: 30px; height: 30px; }}
  .h-v {{ font-size: 13px; font-weight: 700; }}
  .hud-widget {{
    width: 280px; border-radius: 24px; padding: 18px 20px;
  }}
  .hud-clock {{ font-size: 40px; font-weight: 800; line-height: 1.05; margin-top: 8px; }}
  .hud-date {{ font-size: 12px; color: {txt_sub}; margin-bottom: 10px; }}
  .hud-mid {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }}
  .hud-mid img {{ width: 48px; height: 48px; }}
  .hud-tiles {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 10px; }}
  .m-tile {{
    background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.18);
    border-radius: 12px; padding: 8px;
  }}
  .m-k {{ font-size: 9.5px; font-weight: 700; color: {txt_sub}; }}
  .m-v {{ font-size: 12.5px; font-weight: 700; margin-top: 2px; }}
  .daily-row {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; text-align: center; }}
  .d-tile {{
    background: rgba(255,255,255,0.10); border: 1px solid rgba(255,255,255,0.16);
    border-radius: 12px; padding: 8px 4px; display: flex; flex-direction: column; align-items: center; gap: 3px;
  }}
  .d-k {{ font-size: 9.5px; font-weight: 700; color: {txt_sub}; }}
  .d-tile img {{ width: 26px; height: 26px; }}
  .d-v {{ font-size: 10.5px; font-weight: 700; }}
  .dot-widget {{
    width: 84px; height: 84px; border-radius: 28px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    cursor: pointer;
    box-shadow: 0 18px 42px rgba(2,6,23,0.45), 0 0 28px rgba(56,189,248,0.35), inset 0 1px 0 rgba(255,255,255,0.5);
  }}
  .dot-widget:hover {{ transform: scale(1.06); }}
  .dot-widget img {{ width: 34px; height: 34px; }}
  .dot-widget span {{ font-size: 16px; font-weight: 800; }}
  .pill-widget {{
    border-radius: 22px; padding: 10px 18px;
    display: inline-flex; align-items: center; gap: 10px; cursor: pointer;
  }}
  .pill-widget img {{ width: 34px; height: 34px; }}
  .pill-widget .pt {{ font-size: 20px; font-weight: 800; }}
  .pill-widget .pc {{ font-size: 13px; font-weight: 600; color: {txt_sub}; }}
  .collapse-btn {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 22px; height: 22px; border-radius: 50%;
    background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.28);
    color: {txt_main}; font-size: 12px; cursor: pointer; margin-left: 8px;
  }}
</style>
</head>
<body>
<div class="desktop-wall">
  <div class="wall-badge">Windows Desktop Wallpaper Preview · Click dot/pill to morph</div>
  <div id="stage"></div>
</div>
<script>
const SKIN = {json.dumps(skin)};
const stage = document.getElementById('stage');
let collapsed = (SKIN === 'dot' || SKIN === 'pill');

const cardHTML = `
  <div class="glass card-widget">
    <div class="card-top">
      <div class="card-left">
        <img src="{icon_url}" alt="{desc}" />
        <div>
          <div class="city">{city_label}</div>
          <div class="big-t">{temp_disp}{temp_unit}</div>
        </div>
      </div>
      <div class="card-right">
        <div class="sub">{aqi_txt} · 💧 {humidity}% <button class="collapse-btn" onclick="toggleMorph()" title="Morph to GPT Dot">•</button></div>
        <div class="cond">{desc}</div>
        <div class="sub">Feels {feels_disp}{temp_unit} · {wind_disp} {wind_unit}</div>
      </div>
    </div>
    <div class="divider"></div>
    <div class="hourly-row">{hourly_items}</div>
  </div>
`;

const hudHTML = `
  <div class="glass hud-widget">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <span class="city">{city_label}</span>
      <button class="collapse-btn" onclick="toggleMorph()" title="Morph to GPT Dot">•</button>
    </div>
    <div class="hud-clock">{now_local.strftime("%H:%M")}</div>
    <div class="hud-date">{now_local.strftime("%A, %B %d")}</div>
    <div class="hud-mid">
      <div>
        <div class="big-t" style="font-size:34px;">{temp_disp}{temp_unit}</div>
        <div class="sub">{desc} · Feels {feels_disp}°</div>
      </div>
      <img src="{icon_url}" alt="{desc}" />
    </div>
    <div class="hud-tiles">
      <div class="m-tile"><div class="m-k">HUMIDITY</div><div class="m-v">{humidity}%</div></div>
      <div class="m-tile"><div class="m-k">WIND</div><div class="m-v">{wind_disp} {wind_unit}</div></div>
      <div class="m-tile"><div class="m-k">AIR</div><div class="m-v">{aqi_txt.replace("AQI ", "")}</div></div>
    </div>
    <div class="daily-row">{daily_items}</div>
  </div>
`;

const dotHTML = `
  <div class="glass dot-widget" onclick="toggleMorph()" title="Click to expand">
    <img src="{icon_url}" alt="{desc}" />
    <span>{temp_disp}°</span>
  </div>
`;

const pillHTML = `
  <div class="glass pill-widget" onclick="toggleMorph()" title="Click to expand">
    <img src="{icon_url}" alt="{desc}" />
    <span class="pt">{temp_disp}{temp_unit}</span>
    <span class="pc">{city_label}</span>
  </div>
`;

function render() {{
  if (collapsed) {{
    stage.innerHTML = (SKIN === 'pill') ? pillHTML : dotHTML;
  }} else {{
    stage.innerHTML = (SKIN === 'hud') ? hudHTML : cardHTML;
  }}
}}
window.toggleMorph = function () {{
  collapsed = !collapsed;
  render();
}};
render();
</script>
</body>
</html>"""

    st.iframe(
        preview_html,
        height=478,
        alt=f"Interactive Windows Liquid Glass desktop widget preview for {city_label}",
    )


_PIP_WIDGET_COMPONENT = st.components.v2.component(
    "atmosphere_pip_widget_launcher",
    html="""
    <div class="pip-wrap">
      <button id="pip-btn" type="button" class="pip-btn">Pop Out Floating Widget</button>
      <div id="pip-note" class="pip-note"></div>
    </div>
    """,
    css="""
    .pip-wrap {
      display: flex;
      flex-direction: column;
      gap: 6px;
      width: 100%;
    }
    .pip-btn {
      width: 100%;
      padding: 0.55rem 0.9rem;
      border: 1px solid var(--st-primary-color, #0369a1);
      border-radius: var(--st-button-radius, 0.6rem);
      background: var(--st-primary-color, #0369a1);
      color: #ffffff;
      font-family: var(--st-font, sans-serif);
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      transition: filter 0.15s ease, transform 0.1s ease;
    }
    .pip-btn:hover {
      filter: brightness(1.08);
    }
    .pip-btn:active {
      transform: scale(0.99);
    }
    .pip-note {
      font-family: var(--st-font, sans-serif);
      font-size: 12px;
      color: var(--st-text-color, #64748b);
      opacity: 0.85;
    }
    """,
    js="""
    export default function (component) {
      const { data, parentElement } = component;
      const btn = parentElement.querySelector("#pip-btn");
      const note = parentElement.querySelector("#pip-note");
      if (!btn || !data) return;

      btn.textContent = data.buttonLabel || "Pop Out Floating Widget";

      const buildWidgetDoc = (win, wData) => {
        const doc = win.document;
        const sizes = {
          card: [472, 234],
          hud: [302, 396],
          pill: [228, 86],
          dot: [112, 112],
        };
        let curSkin = wData.skin || "card";
        const expandedSkin = (curSkin === "hud") ? "hud" : "card";

        doc.open();
        doc.write(`<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<title>${wData.city} · Atmosphere</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 100%; height: 100%; overflow: hidden;
    font-family: 'Segoe UI', -apple-system, sans-serif;
    background: linear-gradient(135deg, #09142c 0%, #18366c 55%, #2a1a52 100%);
    color: #f8fafc;
    display: flex; align-items: center; justify-content: center;
    padding: 8px;
  }
  .glass {
    width: 100%; height: 100%;
    border-radius: 20px;
    background: rgba(15, 23, 42, 0.56);
    backdrop-filter: blur(24px) saturate(170%);
    border: 1px solid rgba(255, 255, 255, 0.25);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.35);
    padding: 16px 18px;
    display: flex; flex-direction: column; justify-content: space-between;
  }
  .top { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .left { display: flex; align-items: center; gap: 12px; }
  .left img { width: 56px; height: 56px; }
  .city { font-size: 13px; font-weight: 700; opacity: 0.92; }
  .temp { font-size: 42px; font-weight: 800; line-height: 1; }
  .right { text-align: right; font-size: 12px; }
  .cond { font-size: 14px; font-weight: 700; margin-top: 2px; }
  .sub { opacity: 0.82; }
  .div { height: 1px; background: rgba(255,255,255,0.18); margin: 8px 0; }
  .hourly { display: grid; grid-template-columns: repeat(6, 1fr); gap: 6px; text-align: center; }
  .h-col { display: flex; flex-direction: column; align-items: center; gap: 2px; font-size: 11px; }
  .h-col img { width: 26px; height: 26px; }
  .dot-btn {
    width: 24px; height: 24px; border-radius: 50%;
    background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.28);
    color: #fff; cursor: pointer; font-size: 12px; margin-left: 6px;
  }
  .dot-view {
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    height: 100%; cursor: pointer; text-align: center;
  }
  .dot-view img { width: 38px; height: 38px; }
  .dot-view span { font-size: 18px; font-weight: 800; }
  .pill-view {
    display: flex; align-items: center; justify-content: center; gap: 10px;
    height: 100%; cursor: pointer;
  }
  .pill-view img { width: 36px; height: 36px; }
  .pill-view .pt { font-size: 22px; font-weight: 800; }
  .pill-view .pc { font-size: 13px; opacity: 0.85; }
  .hud-tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 8px 0; }
  .tile { background: rgba(255,255,255,0.12); border-radius: 10px; padding: 7px; font-size: 11px; }
  .daily { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; text-align: center; font-size: 10px; }
  .d-tile { background: rgba(255,255,255,0.10); border-radius: 10px; padding: 6px 3px; }
  .d-tile img { width: 24px; height: 24px; display: block; margin: 2px auto; }
</style>
</head>
<body><div id="root" class="glass"></div></body>
</html>`);
        doc.close();

        const root = doc.getElementById("root");
        const renderView = () => {
          if (curSkin === "dot") {
            root.innerHTML = `<div class="dot-view" id="morph"><img src="${wData.icon}" /><span>${wData.temp}</span></div>`;
          } else if (curSkin === "pill") {
            root.innerHTML = `<div class="pill-view" id="morph"><img src="${wData.icon}" /><span class="pt">${wData.temp}</span><span class="pc">${wData.cityShort}</span></div>`;
          } else if (curSkin === "hud") {
            const dHtml = (wData.daily || []).map(d =>
              `<div class="d-tile"><div>${d.day}</div><img src="${d.icon}" /><div>${d.hi}/${d.lo}</div></div>`
            ).join("");
            root.innerHTML = `
              <div class="top"><span class="city">${wData.city}</span><button class="dot-btn" id="morph" title="Minimize to Dot">•</button></div>
              <div style="font-size:34px;font-weight:800;line-height:1.1;">${wData.clock}</div>
              <div class="sub" style="font-size:11px;">${wData.dateStr}</div>
              <div class="top" style="margin-top:6px;">
                <div><div class="temp" style="font-size:30px;">${wData.temp}</div><div class="sub">${wData.desc}</div></div>
                <img src="${wData.icon}" style="width:48px;height:48px;" />
              </div>
              <div class="hud-tiles">
                <div class="tile"><div class="sub">HUM</div><b>${wData.humidity}%</b></div>
                <div class="tile"><div class="sub">WIND</div><b>${wData.wind}</b></div>
                <div class="tile"><div class="sub">AQI</div><b>${wData.aqi}</b></div>
              </div>
              <div class="daily">${dHtml}</div>
            `;
          } else {
            const hHtml = (wData.hourly || []).map(h =>
              `<div class="h-col"><span class="sub">${h.t}</span><img src="${h.icon}" /><b>${h.temp}</b></div>`
            ).join("");
            root.innerHTML = `
              <div class="top">
                <div class="left">
                  <img src="${wData.icon}" />
                  <div><div class="city">${wData.city}</div><div class="temp">${wData.temp}</div></div>
                </div>
                <div class="right">
                  <div class="sub">${wData.aqi} · 💧 ${wData.humidity}% <button class="dot-btn" id="morph" title="Minimize to Dot">•</button></div>
                  <div class="cond">${wData.desc}</div>
                  <div class="sub">Feels ${wData.feels} · ${wData.wind}</div>
                </div>
              </div>
              <div class="div"></div>
              <div class="hourly">${hHtml}</div>
            `;
          }
          const morphBtn = doc.getElementById("morph");
          if (morphBtn) {
            morphBtn.onclick = () => {
              curSkin = (curSkin === "dot" || curSkin === "pill") ? expandedSkin : "dot";
              const [nw, nh] = sizes[curSkin] || [472, 234];
              try { win.resizeTo(nw, nh); } catch (e) {}
              renderView();
            };
          }
        };
        renderView();
      };

      btn.onclick = async () => {
        const sizes = { card: [472, 234], hud: [302, 396], pill: [228, 86], dot: [112, 112] };
        const [w, h] = sizes[data.skin || "card"] || [472, 234];
        try {
          if ("documentPictureInPicture" in window) {
            const pipWin = await window.documentPictureInPicture.requestWindow({ width: w, height: h });
            buildWidgetDoc(pipWin, data);
            note.textContent = "Floating Always-on-Top widget opened!";
            return;
          }
        } catch (err) {
          // Fallback to standalone popup window below
        }
        const pop = window.open("", "AtmosphereWidget", `popup=yes,width=${w},height=${h},resizable=yes`);
        if (pop) {
          buildWidgetDoc(pop, data);
          note.textContent = "Floating widget window opened!";
        } else {
          note.textContent = "Allow popups for this site to open the floating widget.";
        }
      };
    }
    """,
)


def render_web_popout_widget_button(
    current: dict[str, Any],
    hourly_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    temp_unit: str,
    wind_unit: str,
    skin: str = "card",
    aqi_value: int | None = None,
) -> None:
    """Render a 1-click browser button that pops out an Always-on-Top PiP/popup weather widget."""
    main = current.get("main", {})
    wind = current.get("wind", {})
    sys_info = current.get("sys", {})
    weather = (current.get("weather") or [{}])[0]
    tz_offset = int(current.get("timezone", 0))
    now_local = format_local_dt(int(current.get("dt", 0)), tz_offset)

    temp_c = float(main.get("temp", 0.0))
    feels_c = float(main.get("feels_like", temp_c))
    city_name = str(current.get("name", "City"))
    country = str(sys_info.get("country", ""))

    hourly_payload = []
    if not hourly_df.empty:
        for row in hourly_df.head(6).itertuples():
            hourly_payload.append(
                {
                    "t": row.datetime.strftime("%I%p").lstrip("0"),
                    "temp": f"{round(row.temp)}°",
                    "icon": get_meteocon_url(
                        str(row.condition),
                        int(row.weather_id) if pd.notna(row.weather_id) else None,
                        str(row.icon),
                    ),
                }
            )

    daily_payload = []
    if not daily_df.empty:
        for idx, row in enumerate(daily_df.head(4).itertuples()):
            daily_payload.append(
                {
                    "day": "TODAY" if idx == 0 else row.day_label.split()[0].upper(),
                    "hi": f"{round(row.high)}°",
                    "lo": f"{round(row.low)}°",
                    "icon": str(row.icon_url),
                }
            )

    payload = {
        "buttonLabel": "Pop Out Floating Widget (1-Click)",
        "skin": skin,
        "city": f"{city_name}, {country}".strip(", "),
        "cityShort": city_name,
        "temp": f"{round(convert_temp(temp_c, temp_unit))}{temp_unit}",
        "feels": f"{round(convert_temp(feels_c, temp_unit))}{temp_unit}",
        "humidity": int(main.get("humidity", 0)),
        "wind": f"{convert_wind(float(wind.get('speed', 0.0)), wind_unit)} {wind_unit}",
        "aqi": f"AQI {aqi_value}/5" if aqi_value else "AQI —",
        "desc": str(weather.get("description", "Clear")).title(),
        "icon": get_meteocon_url(str(weather.get("main", "Clear")), weather.get("id"), str(weather.get("icon", "01d"))),
        "clock": now_local.strftime("%H:%M"),
        "dateStr": now_local.strftime("%A, %B %d"),
        "hourly": hourly_payload,
        "daily": daily_payload,
    }
    _PIP_WIDGET_COMPONENT(data=payload, key="pip_widget_launcher")
