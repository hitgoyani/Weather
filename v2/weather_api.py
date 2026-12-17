"""Free-tier weather API client, caching, unit conversion, and meteorological helpers."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import requests
import streamlit as st

OWM_BASE = "https://api.openweathermap.org"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
METEOCONS_BASE = (
    "https://cdn.jsdelivr.net/gh/basmilius/weather-icons@dev/production/fill/svg"
)

AQI_LABELS = {
    1: ("Good", "green", "Clean air; ideal for outdoor activities."),
    2: ("Fair", "blue", "Acceptable air quality for most people."),
    3: ("Moderate", "yellow", "Sensitive groups should limit prolonged exertion."),
    4: ("Poor", "orange", "Reduce intense outdoor exercise if sensitive."),
    5: ("Very Poor", "red", "Avoid prolonged outdoor exertion."),
}

COMPASS_POINTS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]

COMPASS_8 = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def get_meteocon_url(weather_main: str, weather_id: int | None = None, icon: str = "") -> str:
    """Map an OpenWeatherMap condition to a verified animated Bas Milius Meteocon SVG."""
    is_night = icon.endswith("n")
    day_night = "night" if is_night else "day"

    if weather_id is not None:
        if 200 <= weather_id < 300:
            return f"{METEOCONS_BASE}/thunderstorms-rain.svg"
        if 300 <= weather_id < 400:
            return f"{METEOCONS_BASE}/drizzle.svg"
        if 500 <= weather_id < 600:
            return f"{METEOCONS_BASE}/rain.svg"
        if 600 <= weather_id < 700:
            return f"{METEOCONS_BASE}/snow.svg"
        if weather_id == 701:
            return f"{METEOCONS_BASE}/mist.svg"
        if weather_id == 711:
            return f"{METEOCONS_BASE}/smoke.svg"
        if weather_id == 721:
            return f"{METEOCONS_BASE}/haze.svg"
        if weather_id in (731, 751, 761, 762):
            return f"{METEOCONS_BASE}/dust.svg"
        if weather_id == 741:
            return f"{METEOCONS_BASE}/fog.svg"
        if weather_id == 771:
            return f"{METEOCONS_BASE}/wind.svg"
        if weather_id == 781:
            return f"{METEOCONS_BASE}/tornado.svg"
        if weather_id == 800:
            return f"{METEOCONS_BASE}/clear-{day_night}.svg"
        if weather_id in (801, 802):
            return f"{METEOCONS_BASE}/partly-cloudy-{day_night}.svg"
        if weather_id in (803, 804):
            return f"{METEOCONS_BASE}/overcast-{day_night}.svg"

    fallback = {
        "Clear": f"clear-{day_night}.svg",
        "Clouds": f"partly-cloudy-{day_night}.svg",
        "Rain": "rain.svg",
        "Drizzle": "drizzle.svg",
        "Thunderstorm": "thunderstorms-rain.svg",
        "Snow": "snow.svg",
        "Mist": "mist.svg",
        "Fog": "fog.svg",
        "Haze": "haze.svg",
        "Smoke": "smoke.svg",
        "Dust": "dust.svg",
        "Sand": "dust.svg",
        "Ash": "smoke.svg",
        "Squall": "wind.svg",
        "Tornado": "tornado.svg",
    }
    filename = fallback.get(weather_main, f"partly-cloudy-{day_night}.svg")
    return f"{METEOCONS_BASE}/{filename}"


def degrees_to_compass(deg: float | int | None) -> str:
    """Convert wind direction in degrees to a 16-point compass label."""
    if deg is None:
        return "—"
    idx = round((deg % 360) / 22.5) % 16
    return COMPASS_POINTS[idx]


def degrees_to_8point(deg: float | int | None) -> str:
    """Convert wind direction in degrees to an 8-point compass sector."""
    if deg is None:
        return "N"
    idx = round((deg % 360) / 45.0) % 8
    return COMPASS_8[idx]


def compute_dew_point_c(temp_c: float, humidity: float) -> float:
    """Calculate dew point (°C) using the Magnus-Tetens approximation."""
    rh = max(1.0, min(100.0, float(humidity)))
    a, b = 17.625, 243.04
    gamma = math.log(rh / 100.0) + (a * temp_c) / (b + temp_c)
    return round((b * gamma) / (a - gamma), 1)


def convert_temp(temp_c: float, temp_unit: str) -> float:
    """Convert Celsius temperature to °C or °F."""
    if temp_unit == "°F":
        return round(temp_c * 9.0 / 5.0 + 32.0, 1)
    return round(temp_c, 1)


def convert_wind(speed_ms: float, wind_unit: str) -> float:
    """Convert m/s wind speed to m/s, km/h, or mph."""
    if wind_unit == "km/h":
        return round(speed_ms * 3.6, 1)
    if wind_unit == "mph":
        return round(speed_ms * 2.23694, 1)
    return round(speed_ms, 1)


def format_coords(lat: float, lon: float) -> str:
    """Format latitude and longitude with proper N/S and E/W hemispheres."""
    lat_dir = "N" if lat >= 0 else "S"
    lon_dir = "E" if lon >= 0 else "W"
    return f"{abs(lat):.2f}°{lat_dir}, {abs(lon):.2f}°{lon_dir}"


def detect_weather_alerts(
    temp_c: float,
    wind_ms: float,
    condition: str,
    pop_next_24h: int,
    uv_index: float | None,
    aqi: int | None,
) -> list[tuple[str, str]]:
    """Return active weather/health alerts as (severity, message) tuples."""
    alerts: list[tuple[str, str]] = []
    if condition in ("Thunderstorm", "Tornado", "Squall"):
        alerts.append(("error", f"Severe weather alert: {condition} active in the area."))
    if temp_c >= 38.0:
        alerts.append(("warning", f"Extreme heat advisory ({temp_c:.1f}°C) — limit midday sun and stay hydrated."))
    elif temp_c <= 2.0:
        alerts.append(("warning", f"Near-freezing conditions ({temp_c:.1f}°C) — watch for frost or icy roads."))
    if wind_ms >= 12.0:
        alerts.append(("warning", f"Strong wind advisory ({wind_ms:.1f} m/s) — expect strong gusts outdoors."))
    if pop_next_24h >= 75:
        alerts.append(("info", f"High precipitation likelihood ({pop_next_24h}%) expected within the next 24 hours."))
    if uv_index is not None and uv_index >= 8.0:
        alerts.append(("warning", f"Very high UV index ({uv_index:.1f}) — wear SPF 30+ sun protection."))
    if aqi is not None and aqi >= 4:
        alerts.append(("warning", f"Poor air quality (AQI {aqi}/5) — reduce strenuous outdoor exercise."))
    return alerts


def format_local_dt(unix_ts: int, tz_offset_sec: int) -> datetime:
    """Convert a UTC UNIX timestamp into a city-local naive datetime."""
    tz = timezone(timedelta(seconds=tz_offset_sec))
    return datetime.fromtimestamp(unix_ts, tz=tz).replace(tzinfo=None)


def _owm_get(path: str, params: dict[str, Any]) -> tuple[dict[str, Any] | list[Any] | None, str | None]:
    """Perform an OpenWeatherMap GET request and normalize API error messages."""
    try:
        resp = requests.get(f"{OWM_BASE}{path}", params=params, timeout=10)
    except requests.RequestException as exc:
        return None, f"Network error reaching OpenWeatherMap: {exc}"

    if resp.status_code == 200:
        return resp.json(), None
    if resp.status_code == 401:
        return None, "Invalid or inactive OpenWeatherMap API key (HTTP 401)."
    if resp.status_code == 404:
        return None, "City not found. Check spelling or include country code (e.g. Surat, IN)."
    if resp.status_code == 429:
        return None, "OpenWeatherMap free-tier rate limit reached (HTTP 429). Please wait a minute."
    return None, f"OpenWeatherMap error (HTTP {resp.status_code})."


@st.cache_data(ttl="1h", max_entries=100, show_spinner=False)
def geocode_city(query: str, api_key: str, limit: int = 5) -> tuple[list[dict[str, Any]], str | None]:
    """Resolve city search text into matching coordinates via OWM Geocoding API."""
    clean = query.strip()
    if not clean:
        return [], "Please enter a city name."
    data, err = _owm_get("/geo/1.0/direct", {"q": clean, "limit": limit, "appid": api_key})
    if err:
        return [], err
    if not isinstance(data, list) or not data:
        return [], f"No matching locations found for '{clean}'."

    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in data:
        name = item.get("name", clean)
        state = item.get("state", "")
        country = item.get("country", "")
        key = (name.lower(), state.lower(), country.lower())
        if key in seen:
            continue
        seen.add(key)
        parts = [p for p in (name, state, country) if p]
        results.append(
            {
                "name": name,
                "state": state,
                "country": country,
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "label": ", ".join(parts),
            }
        )

    # Prefer OpenWeatherMap's primary (most populous) match first when multiple cities share a name
    if len(results) > 1 and "," not in clean:
        primary, _ = _owm_get("/data/2.5/weather", {"q": clean, "appid": api_key})
        if isinstance(primary, dict):
            p_country = str(primary.get("sys", {}).get("country", "")).upper()
            p_coord = primary.get("coord", {})
            p_lat = float(p_coord.get("lat", 0.0))
            p_lon = float(p_coord.get("lon", 0.0))
            results.sort(
                key=lambda r: (
                    0 if r["country"].upper() == p_country else 1,
                    (r["lat"] - p_lat) ** 2 + (r["lon"] - p_lon) ** 2,
                )
            )

    return results, None


@st.cache_data(ttl="5m", max_entries=100, refresh_mode="background", show_spinner=False)
def fetch_current_weather(
    lat: float, lon: float, api_key: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch current weather conditions in metric units for coordinates."""
    data, err = _owm_get(
        "/data/2.5/weather",
        {"lat": round(lat, 4), "lon": round(lon, 4), "appid": api_key, "units": "metric"},
    )
    if err or not isinstance(data, dict):
        return None, err
    return data, None


@st.cache_data(ttl="10m", max_entries=100, refresh_mode="background", show_spinner=False)
def fetch_forecast(
    lat: float, lon: float, api_key: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch 5-day / 3-hour forecast in metric units."""
    data, err = _owm_get(
        "/data/2.5/forecast",
        {"lat": round(lat, 4), "lon": round(lon, 4), "appid": api_key, "units": "metric"},
    )
    if err or not isinstance(data, dict):
        return None, err
    return data, None


@st.cache_data(ttl="10m", max_entries=100, refresh_mode="background", show_spinner=False)
def fetch_air_pollution(lat: float, lon: float, api_key: str) -> dict[str, Any]:
    """Fetch current and forecast air quality data from OWM Air Pollution API."""
    current, _ = _owm_get(
        "/data/2.5/air_pollution",
        {"lat": round(lat, 4), "lon": round(lon, 4), "appid": api_key},
    )
    forecast, _ = _owm_get(
        "/data/2.5/air_pollution/forecast",
        {"lat": round(lat, 4), "lon": round(lon, 4), "appid": api_key},
    )
    return {
        "current": current if isinstance(current, dict) else None,
        "forecast": forecast if isinstance(forecast, dict) else None,
    }


@st.cache_data(ttl="15m", max_entries=100, refresh_mode="background", show_spinner=False)
def fetch_open_meteo_uv(lat: float, lon: float) -> dict[str, Any] | None:
    """Fetch free UV index & elevation from Open-Meteo (no API key required)."""
    try:
        resp = requests.get(
            OPEN_METEO_URL,
            params={
                "latitude": round(lat, 4),
                "longitude": round(lon, 4),
                "current": "uv_index",
                "hourly": "uv_index,uv_index_clear_sky",
                "daily": "uv_index_max",
                "timezone": "auto",
                "forecast_days": 5,
            },
            timeout=8,
        )
        if resp.status_code == 200:
            return resp.json()
    except requests.RequestException:
        return None
    return None


@st.cache_data(ttl="5m", max_entries=50, show_spinner=False)
def fetch_city_snapshot(city_query: str, api_key: str) -> dict[str, Any] | None:
    """Fetch current weather + AQI snapshot for a single city name."""
    data, err = _owm_get(
        "/data/2.5/weather",
        {"q": city_query, "appid": api_key, "units": "metric"},
    )
    if err or not isinstance(data, dict):
        return None

    coord = data.get("coord", {})
    lat, lon = coord.get("lat"), coord.get("lon")
    aqi_val = None
    pm25 = None
    if lat is not None and lon is not None:
        air_cur, _ = _owm_get(
            "/data/2.5/air_pollution",
            {"lat": round(lat, 4), "lon": round(lon, 4), "appid": api_key},
        )
        if isinstance(air_cur, dict) and air_cur.get("list"):
            entry = air_cur["list"][0]
            aqi_val = entry.get("main", {}).get("aqi")
            pm25 = entry.get("components", {}).get("pm2_5")

    main = data.get("main", {})
    wind = data.get("wind", {})
    weather = (data.get("weather") or [{}])[0]
    return {
        "city": data.get("name", city_query),
        "country": data.get("sys", {}).get("country", ""),
        "lat": lat,
        "lon": lon,
        "temp_c": main.get("temp", 0.0),
        "feels_like_c": main.get("feels_like", 0.0),
        "humidity": main.get("humidity", 0),
        "pressure": main.get("pressure", 0),
        "wind_ms": wind.get("speed", 0.0),
        "wind_deg": wind.get("deg", 0),
        "clouds": data.get("clouds", {}).get("all", 0),
        "condition": weather.get("main", "Clear"),
        "description": weather.get("description", "").title(),
        "weather_id": weather.get("id"),
        "icon": weather.get("icon", ""),
        "aqi": aqi_val,
        "pm2_5": pm25,
    }


def parse_forecast_frames(
    forecast_json: dict[str, Any], tz_offset_sec: int, temp_unit: str, wind_unit: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert raw 3-hourly OWM forecast JSON into hourly and daily DataFrames."""
    items = forecast_json.get("list", [])
    rows: list[dict[str, Any]] = []
    for item in items:
        local_dt = format_local_dt(int(item["dt"]), tz_offset_sec)
        main = item.get("main", {})
        wind = item.get("wind", {})
        weather = (item.get("weather") or [{}])[0]
        rain_3h = float(item.get("rain", {}).get("3h", 0.0))
        snow_3h = float(item.get("snow", {}).get("3h", 0.0))
        temp_c = float(main.get("temp", 0.0))
        feels_c = float(main.get("feels_like", temp_c))
        speed_ms = float(wind.get("speed", 0.0))
        deg = float(wind.get("deg", 0.0))

        rows.append(
            {
                "datetime": local_dt,
                "time_label": local_dt.strftime("%a %H:%M"),
                "date_str": local_dt.strftime("%Y-%m-%d"),
                "day_label": local_dt.strftime("%a %d %b"),
                "temp": convert_temp(temp_c, temp_unit),
                "feels_like": convert_temp(feels_c, temp_unit),
                "temp_c": temp_c,
                "temp_min_c": float(main.get("temp_min", temp_c)),
                "temp_max_c": float(main.get("temp_max", temp_c)),
                "humidity": int(main.get("humidity", 0)),
                "pressure": int(main.get("pressure", 1013)),
                "clouds": int(item.get("clouds", {}).get("all", 0)),
                "wind_speed": convert_wind(speed_ms, wind_unit),
                "wind_ms": speed_ms,
                "wind_deg": deg,
                "wind_sector": degrees_to_8point(deg),
                "pop_pct": round(float(item.get("pop", 0.0)) * 100),
                "precip_mm": round(rain_3h + snow_3h, 2),
                "condition": weather.get("main", "Clear"),
                "description": weather.get("description", "").title(),
                "weather_id": weather.get("id"),
                "icon": weather.get("icon", "01d"),
            }
        )

    hourly_df = pd.DataFrame(rows)
    if hourly_df.empty:
        return hourly_df, pd.DataFrame()

    daily_rows: list[dict[str, Any]] = []
    for date_str, grp in hourly_df.groupby("date_str", sort=False):
        mid_row = grp.iloc[len(grp) // 2]
        # Prefer daytime icon for daily card summary
        day_rows = grp[grp["icon"].str.endswith("d")]
        rep = day_rows.iloc[len(day_rows) // 2] if not day_rows.empty else mid_row
        low_c = float(grp["temp_min_c"].min())
        high_c = float(grp["temp_max_c"].max())
        low_val = convert_temp(low_c, temp_unit)
        high_val = convert_temp(high_c, temp_unit)

        daily_rows.append(
            {
                "date_str": date_str,
                "day_label": grp["day_label"].iloc[0],
                "low": low_val,
                "high": high_val,
                "range": round(max(0.1, high_val - low_val), 1),
                "pop_pct": int(grp["pop_pct"].max()),
                "precip_mm": round(float(grp["precip_mm"].sum()), 1),
                "humidity": round(float(grp["humidity"].mean())),
                "wind_speed": round(float(grp["wind_speed"].mean()), 1),
                "condition": rep["condition"],
                "description": rep["description"],
                "weather_id": rep["weather_id"],
                "icon": rep["icon"],
                "icon_url": get_meteocon_url(
                    str(rep["condition"]),
                    int(rep["weather_id"]) if pd.notna(rep["weather_id"]) else None,
                    str(rep["icon"]),
                ),
            }
        )

    daily_df = pd.DataFrame(daily_rows).head(5)
    return hourly_df, daily_df


def build_weather_advisory(
    temp_c: float,
    feels_like_c: float,
    humidity: int,
    wind_ms: float,
    condition: str,
    pop_next_24h: int,
    uv_index: float | None,
    aqi: int | None,
) -> dict[str, Any]:
    """Generate meteorological comfort score, outfit, and activity guidance."""
    score = 100
    if temp_c < 10 or temp_c > 34:
        score -= 22
    elif temp_c < 16 or temp_c > 29:
        score -= 10
    if humidity > 78 or humidity < 20:
        score -= 12
    if wind_ms > 10:
        score -= 15
    elif wind_ms > 6:
        score -= 6
    if condition in ("Rain", "Drizzle", "Thunderstorm", "Snow", "Tornado", "Squall"):
        score -= 25
    elif pop_next_24h >= 60:
        score -= 10
    if uv_index is not None and uv_index >= 8:
        score -= 10
    if aqi is not None and aqi >= 4:
        score -= 20
    elif aqi == 3:
        score -= 8
    score = max(15, min(100, score))

    if score >= 80:
        comfort_label, comfort_color = "Optimal Outdoors", "green"
    elif score >= 60:
        comfort_label, comfort_color = "Pleasant", "blue"
    elif score >= 40:
        comfort_label, comfort_color = "Use Caution", "orange"
    else:
        comfort_label, comfort_color = "Challenging", "red"

    if feels_like_c >= 33:
        outfit = "Ultra-light breathable cotton, sunglasses, and stay hydrated."
    elif feels_like_c >= 24:
        outfit = "Light t-shirt or breathable shirt; sun protection advised."
    elif feels_like_c >= 16:
        outfit = "Light jacket or long sleeves for comfortable layering."
    elif feels_like_c >= 7:
        outfit = "Warm sweater or insulated jacket recommended."
    else:
        outfit = "Heavy coat, thermal layers, gloves, and warm footwear."

    if condition in ("Rain", "Drizzle", "Thunderstorm") or pop_next_24h >= 50:
        outfit += " Carry an umbrella or waterproof shell."

    tips: list[tuple[str, str]] = []
    if uv_index is not None:
        if uv_index >= 8:
            tips.append((":material/wb_sunny: High UV", f"UV {uv_index:.1f} — wear SPF 30+ and limit midday sun."))
        elif uv_index >= 3:
            tips.append((":material/sunny: Moderate UV", f"UV {uv_index:.1f} — sunglasses recommended outdoors."))
        else:
            tips.append((":material/shield: Low UV", f"UV {uv_index:.1f} — minimal sun protection needed."))

    if aqi is not None:
        aqi_name, _, aqi_desc = AQI_LABELS.get(aqi, ("Unknown", "gray", ""))
        tips.append((f":material/air: Air Quality: {aqi_name}", aqi_desc))

    if pop_next_24h >= 45:
        tips.append((":material/umbrella: Rain Alert", f"Up to {pop_next_24h}% chance of precipitation in the next 24h."))
    elif wind_ms >= 8:
        tips.append((":material/air: Breezy Conditions", "Expect noticeable gusts; secure lightweight outdoor items."))
    else:
        tips.append((":material/directions_run: Activity Window", "Favorable wind & sky conditions for walking or cycling."))

    return {
        "score": score,
        "comfort_label": comfort_label,
        "comfort_color": comfort_color,
        "outfit": outfit,
        "tips": tips,
    }
