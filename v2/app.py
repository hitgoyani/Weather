"""Atmosphere v2.0 — Real-time 3D weather intelligence powered by free-tier APIs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from weather_3d import (
    render_3d_weather_hero,
    render_5day_outlook_cards,
    render_web_popout_widget_button,
    render_widget_studio_preview,
)
from weather_api import (
    AQI_LABELS,
    build_weather_advisory,
    compute_dew_point_c,
    convert_temp,
    convert_wind,
    degrees_to_compass,
    detect_weather_alerts,
    fetch_air_pollution,
    fetch_city_snapshot,
    fetch_current_weather,
    fetch_forecast,
    fetch_open_meteo_uv,
    format_coords,
    geocode_city,
    parse_forecast_frames,
)
from weather_charts import (
    RADAR_LAYERS,
    render_3d_radar_map,
    render_aqi_section,
    render_city_comparison_chart,
    render_daily_range_chart,
    render_hourly_combo_chart,
    render_pressure_clouds_chart,
    render_uv_section,
    render_wind_rose_chart,
)

APP_VERSION = "2.0.0"
DEFAULT_CITY = "Surat"
DEFAULT_PINNED = ["Surat", "Mumbai", "New Delhi", "London", "Tokyo"]

st.set_page_config(
    page_title="Atmosphere · Weather Intelligence v2.0",
    page_icon=":material/partly_cloudy_day:",
    layout="wide",
)

# Initialize persistent session state
if "pinned_cities" not in st.session_state:
    st.session_state.pinned_cities = DEFAULT_PINNED.copy()
if "active_city_query" not in st.session_state:
    st.session_state.active_city_query = st.query_params.get("city", DEFAULT_CITY)
if "city_search_input" not in st.session_state:
    st.session_state.city_search_input = st.session_state.active_city_query


def _on_pin_selected() -> None:
    picked = st.session_state.get("pinned_selector")
    if picked:
        st.session_state.active_city_query = picked
        st.session_state.city_search_input = picked
        st.query_params["city"] = picked


def _on_search_submit() -> None:
    cleaned = st.session_state.get("city_search_input", "").strip()
    if cleaned:
        st.session_state.active_city_query = cleaned
        st.query_params["city"] = cleaned
        match = next(
            (p for p in st.session_state.pinned_cities if p.lower() == cleaned.lower()),
            None,
        )
        st.session_state.pinned_selector = match


def _get_api_key() -> str:
    """Resolve OpenWeatherMap API key from session override, st.secrets, or env."""
    override = st.session_state.get("custom_owm_key", "").strip()
    if override:
        return override
    try:
        secret_key = str(st.secrets.get("OPENWEATHER_API_KEY", "")).strip()
        if secret_key:
            return secret_key
    except Exception:
        pass
    return (os.getenv("OPENWEATHER_API_KEY") or os.getenv("WEATHER_API_KEY") or "").strip()


# --- Sidebar: Global Settings & Watchlist ---
with st.sidebar:
    st.markdown("### :material/partly_cloudy_day: Atmosphere")
    st.caption(f"Version {APP_VERSION} · Weather Intelligence")

    temp_unit = st.segmented_control(
        "Temperature unit",
        ["°C", "°F"],
        default="°C",
        required=True,
        key="temp_unit",
        bind="query-params",
    )
    wind_unit = st.segmented_control(
        "Wind speed unit",
        ["m/s", "km/h", "mph"],
        default="m/s",
        required=True,
        key="wind_unit",
        bind="query-params",
    )

    st.space("small")
    st.markdown("**Pinned cities**")
    st.pills(
        "Pinned cities",
        st.session_state.pinned_cities,
        selection_mode="single",
        key="pinned_selector",
        on_change=_on_pin_selected,
        label_visibility="collapsed",
    )

    with st.expander("API key & data sources", icon=":material/key:"):
        st.text_input(
            "Custom OpenWeatherMap key (optional)",
            type="password",
            key="custom_owm_key",
            help="Leave blank to use .streamlit/secrets.toml",
        )
        st.caption(
            "Free-tier stack: OWM Current, 5-Day Forecast, Geocoding, Air Pollution, "
            "Radar Tiles + Open-Meteo UV Index."
        )
    st.caption("Tip: Toggle Light/Dark mode via ⋮ Settings → Theme.")


api_key = _get_api_key()
if not api_key:
    st.title("Atmosphere weather intelligence", icon=":material/partly_cloudy_day:")
    st.warning(
        "No OpenWeatherMap API key found. Add `OPENWEATHER_API_KEY` in "
        "`.streamlit/secrets.toml` or paste your free key in the sidebar.",
        icon=":material/key:",
    )
    st.stop()


# --- Header & Search Toolbar ---
with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Atmosphere weather intelligence", icon=":material/partly_cloudy_day:", anchor=False)
    st.badge(f"v{APP_VERSION}", color="blue")

with st.form("city_search_form", border=False):
    with st.container(horizontal=True, vertical_alignment="bottom"):
        city_input = st.text_input(
            "Search city",
            key="city_search_input",
            placeholder="Search any city (e.g., Surat, Tokyo, London, IN)...",
            label_visibility="collapsed",
        )
        submitted = st.form_submit_button(
            "Fetch weather",
            type="primary",
            icon=":material/search:",
            on_click=_on_search_submit,
        )

if submitted and not city_input.strip():
    st.warning("Please enter a city name before searching.", icon=":material/warning:")

search_query = st.session_state.active_city_query.strip() or DEFAULT_CITY

# --- Resolve Coordinates via Geocoding API ---
locations, geo_err = geocode_city(search_query, api_key)
if geo_err or not locations:
    st.error(geo_err or "Could not resolve city coordinates.", icon=":material/error:")
    st.stop()

if len(locations) > 1:
    loc_labels = [loc["label"] for loc in locations]
    selected_label = st.selectbox(
        "Multiple matches found — choose exact location",
        loc_labels,
        key=f"disambiguate_{search_query.lower()}",
    )
    active_loc = next(loc for loc in locations if loc["label"] == selected_label)
else:
    active_loc = locations[0]

lat, lon = active_loc["lat"], active_loc["lon"]
city_title = active_loc["name"]

# Pin/unpin action bar
with st.container(horizontal=True, vertical_alignment="center"):
    st.caption(f"Resolved location: **{active_loc['label']}** ({format_coords(lat, lon)})")
    is_pinned = any(p.lower() == city_title.lower() for p in st.session_state.pinned_cities)
    if is_pinned:
        if st.button("Pinned", icon=":material/bookmark_added:", type="secondary", key="unpin_btn"):
            if len(st.session_state.pinned_cities) > 1:
                st.session_state.pinned_cities = [
                    p for p in st.session_state.pinned_cities if p.lower() != city_title.lower()
                ]
                st.rerun()
    else:
        if st.button("Pin city", icon=":material/bookmark_add:", type="secondary", key="pin_btn"):
            st.session_state.pinned_cities.append(city_title)
            st.rerun()


# --- Load Weather, Forecast, Air Quality & UV ---
with st.spinner("Fetching live atmospheric telemetry..."):
    current_data, cur_err = fetch_current_weather(lat, lon, api_key)
    forecast_data, fc_err = fetch_forecast(lat, lon, api_key)
    air_data = fetch_air_pollution(lat, lon, api_key)
    uv_data = fetch_open_meteo_uv(lat, lon)

if cur_err or not current_data:
    st.error(cur_err or "Failed to load current weather.", icon=":material/error:")
    st.stop()

tz_offset = int(current_data.get("timezone", 0))
main_cur = current_data.get("main", {})
wind_cur = current_data.get("wind", {})
weather_cur = (current_data.get("weather") or [{}])[0]

temp_c = float(main_cur.get("temp", 0.0))
feels_c = float(main_cur.get("feels_like", temp_c))
humidity_val = int(main_cur.get("humidity", 0))
wind_ms = float(wind_cur.get("speed", 0.0))
wind_deg = float(wind_cur.get("deg", 0))
clouds_pct = int(current_data.get("clouds", {}).get("all", 0))
condition_main = str(weather_cur.get("main", "Clear"))

aqi_val: int | None = None
if air_data.get("current") and air_data["current"].get("list"):
    aqi_val = int(air_data["current"]["list"][0]["main"]["aqi"])

uv_now: float | None = None
elevation_m: float | None = None
if uv_data:
    uv_now = uv_data.get("current", {}).get("uv_index")
    elevation_m = uv_data.get("elevation")

hourly_df = pd.DataFrame()
daily_df = pd.DataFrame()
if forecast_data and not fc_err:
    hourly_df, daily_df = parse_forecast_frames(forecast_data, tz_offset, temp_unit, wind_unit)

# --- Optional Standalone Widget-Only Mode (?widget=1) ---
if st.query_params.get("widget") == "1":
    w_skin = st.query_params.get("skin", "card")
    w_frost = st.query_params.get("frost", "balanced")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown(f"**{city_title}** · Widget Mode")
        if st.button("Open full dashboard", icon=":material/open_in_full:", type="tertiary"):
            st.query_params.pop("widget", None)
            st.rerun()
    render_widget_studio_preview(
        current=current_data,
        hourly_df=hourly_df,
        daily_df=daily_df,
        temp_unit=temp_unit,
        wind_unit=wind_unit,
        skin=w_skin if w_skin in ("card", "hud", "pill", "dot") else "card",
        frost=w_frost if w_frost in ("balanced", "light", "midnight") else "balanced",
        aqi_value=aqi_val,
    )
    st.stop()

# --- 3D Interactive Atmospheric Hero ---
render_3d_weather_hero(
    current=current_data,
    temp_unit=temp_unit,
    wind_unit=wind_unit,
    aqi_value=aqi_val,
    uv_value=uv_now,
    elevation_m=elevation_m,
)

st.space("small")

# --- KPI Sparkline Row ---
spark_24 = hourly_df.head(8) if not hourly_df.empty else pd.DataFrame()
temp_spark = spark_24["temp"].tolist() if not spark_24.empty else [convert_temp(temp_c, temp_unit)]
hum_spark = spark_24["humidity"].tolist() if not spark_24.empty else [humidity_val]
wind_spark = spark_24["wind_speed"].tolist() if not spark_24.empty else [convert_wind(wind_ms, wind_unit)]
pop_spark = spark_24["pop_pct"].tolist() if not spark_24.empty else [0]
pop_next_24h = int(max(pop_spark)) if pop_spark else 0

temp_disp = convert_temp(temp_c, temp_unit)
feels_disp = convert_temp(feels_c, temp_unit)
dew_disp = convert_temp(compute_dew_point_c(temp_c, humidity_val), temp_unit)
wind_disp = convert_wind(wind_ms, wind_unit)

with st.grid(4, gap="medium"):
    st.metric(
        "Temperature (24h trend)",
        f"{temp_disp}{temp_unit}",
        delta=round(temp_disp - feels_disp, 1),
        delta_description=f"vs feels like ({feels_disp}{temp_unit})",
        icon=":material/thermostat:",
        chart_data=temp_spark,
        chart_type="area",
        border=True,
        height="stretch",
    )
    st.metric(
        "Humidity (24h trend)",
        f"{humidity_val}%",
        delta=f"Dew {dew_disp}{temp_unit}",
        delta_color="off",
        icon=":material/water_drop:",
        chart_data=hum_spark,
        chart_type="line",
        border=True,
        height="stretch",
    )
    st.metric(
        "Wind velocity (24h)",
        f"{wind_disp} {wind_unit}",
        delta=f"Dir {degrees_to_compass(wind_deg)} ({int(wind_deg)}°)",
        delta_color="off",
        icon=":material/air:",
        chart_data=wind_spark,
        chart_type="bar",
        border=True,
        height="stretch",
    )
    st.metric(
        "Rain probability (24h peak)",
        f"{pop_next_24h}%",
        delta=f"Cloud cover {clouds_pct}%",
        delta_color="off",
        icon=":material/rainy:",
        chart_data=pop_spark,
        chart_type="bar",
        border=True,
        height="stretch",
    )

# --- Smart Comfort & Lifestyle Advisor ---
alerts = detect_weather_alerts(
    temp_c=temp_c,
    wind_ms=wind_ms,
    condition=condition_main,
    pop_next_24h=pop_next_24h,
    uv_index=uv_now,
    aqi=aqi_val,
)
for severity, msg in alerts:
    if severity == "error":
        st.error(msg, icon=":material/thunderstorm:")
    elif severity == "warning":
        st.warning(msg, icon=":material/warning:")
    else:
        st.info(msg, icon=":material/umbrella:")

advisory = build_weather_advisory(
    temp_c=temp_c,
    feels_like_c=feels_c,
    humidity=humidity_val,
    wind_ms=wind_ms,
    condition=condition_main,
    pop_next_24h=pop_next_24h,
    uv_index=uv_now,
    aqi=aqi_val,
)

with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Smart comfort & outfit advisory", icon=":material/psychology:")
        st.badge(
            f"{advisory['comfort_label']} · {advisory['score']}/100",
            color=advisory["comfort_color"],
        )
    st.progress(advisory["score"] / 100.0, text=f"Outdoor comfort score: {advisory['score']}/100")
    st.markdown(f"**Outfit recommendation:** {advisory['outfit']}")
    if advisory["tips"]:
        tip_cols = st.columns(len(advisory["tips"]))
        for col, (title, body) in zip(tip_cols, advisory["tips"]):
            with col.container(border=True, height="stretch"):
                st.markdown(f"**{title}**")
                st.caption(body)

st.space("small")

# --- Lazy Multi-Tab Deep Analytics ---
tab_forecast, tab_air, tab_radar, tab_compare, tab_widget, tab_data = st.tabs(
    [
        ":material/monitoring: Forecast & trends",
        ":material/air: Air quality & UV",
        ":material/public: 3D radar & globe",
        ":material/compare_arrows: Compare cities",
        ":material/widgets: Desktop widget",
        ":material/table_chart: Raw data & export",
    ],
    key="main_tabs",
    on_change="rerun",
)

if tab_forecast.open:
    with tab_forecast:
        st.subheader("5-day outlook", icon=":material/calendar_month:")
        render_5day_outlook_cards(daily_df, temp_unit, wind_unit)

        st.space("small")
        with st.container(border=True):
            st.subheader("5-day / 3-hour temperature & rain timeline", icon=":material/show_chart:")
            render_hourly_combo_chart(hourly_df, temp_unit)

        row_cols = st.columns(2)
        with row_cols[0].container(border=True, height="stretch"):
            st.subheader("Daily min–max range", icon=":material/thermostat:")
            render_daily_range_chart(daily_df, temp_unit)
        with row_cols[1].container(border=True, height="stretch"):
            st.subheader("Wind compass rose", icon=":material/explore:")
            render_wind_rose_chart(hourly_df, wind_unit)

        with st.container(border=True):
            st.subheader("Pressure, cloud cover & humidity trend", icon=":material/compress:")
            render_pressure_clouds_chart(hourly_df)

if tab_air.open:
    with tab_air:
        render_aqi_section(air_data, tz_offset)
        render_uv_section(uv_data)

if tab_radar.open:
    with tab_radar:
        with st.container(horizontal=True, vertical_alignment="center"):
            radar_layer = st.segmented_control(
                "Radar overlay",
                list(RADAR_LAYERS.keys()),
                default="Precipitation Radar",
                required=True,
                key="radar_layer_select",
            )
            radar_scope = st.segmented_control(
                "Map scope",
                ["City 3D Radar", "Global Watchlist"],
                default="City 3D Radar",
                required=True,
                key="radar_scope_select",
            )

        snapshots_for_map: list[dict[str, Any]] = []
        if radar_scope == "Global Watchlist":
            for p_city in st.session_state.pinned_cities:
                snap = fetch_city_snapshot(p_city, api_key)
                if snap:
                    snapshots_for_map.append(snap)

        with st.container(border=True):
            render_3d_radar_map(
                lat=lat,
                lon=lon,
                city_only=city_title,
                country_code=active_loc["country"],
                temp_disp=temp_disp,
                temp_unit=temp_unit,
                wind_disp=wind_disp,
                wind_unit=wind_unit,
                condition=condition_main,
                api_key=api_key,
                layer_label=radar_layer,
                compare_snapshots=snapshots_for_map,
                global_view=(radar_scope == "Global Watchlist"),
            )
            st.caption(
                "Live OpenWeatherMap raster tile layers combined with 3D extruded city telemetry columns. "
                "Hold Ctrl + drag to tilt or rotate the 3D perspective."
            )

if tab_compare.open:
    with tab_compare:
        st.subheader("Live watchlist comparison", icon=":material/public:")
        snapshots = []
        for p_city in st.session_state.pinned_cities:
            snap = fetch_city_snapshot(p_city, api_key)
            if snap:
                snapshots.append(snap)

        if not snapshots:
            st.info("Pin at least one valid city in the sidebar to compare.")
        else:
            with st.container(border=True):
                render_city_comparison_chart(snapshots, temp_unit, wind_unit)

            comp_rows = []
            for s in snapshots:
                aqi_num = s.get("aqi")
                aqi_txt = f"{aqi_num}/5 ({AQI_LABELS[aqi_num][0]})" if aqi_num in AQI_LABELS else "—"
                comp_rows.append(
                    {
                        "City": f"{s['city']}, {s['country']}",
                        "Condition": s["description"],
                        "Temp": convert_temp(float(s["temp_c"]), temp_unit),
                        "Feels Like": convert_temp(float(s["feels_like_c"]), temp_unit),
                        "Humidity": int(s["humidity"]),
                        "Clouds": int(s["clouds"]),
                        "Wind": convert_wind(float(s["wind_ms"]), wind_unit),
                        "Pressure (hPa)": int(s["pressure"]),
                        "AQI": aqi_txt,
                    }
                )
            comp_df = pd.DataFrame(comp_rows)
            st.dataframe(
                comp_df,
                hide_index=True,
                width="stretch",
                column_config={
                    "Temp": st.column_config.NumberColumn(f"Temp ({temp_unit})", format="%.1f"),
                    "Feels Like": st.column_config.NumberColumn(f"Feels ({temp_unit})", format="%.1f"),
                    "Humidity": st.column_config.ProgressColumn("Humidity %", min_value=0, max_value=100, format="%d%%"),
                    "Clouds": st.column_config.ProgressColumn("Clouds %", min_value=0, max_value=100, format="%d%%"),
                    "Wind": st.column_config.NumberColumn(f"Wind ({wind_unit})", format="%.1f"),
                },
                alt="Comparison table of live weather metrics across pinned cities",
            )

if tab_widget.open:
    with tab_widget:
        st.subheader("Windows Liquid Glass & GPT-Dot desktop widget", icon=":material/widgets:")
        w_cols = st.columns([1, 2])
        with w_cols[0].container(border=True, height="stretch"):
            st.markdown("**Customize widget**")
            skin_map = {
                "Liquid Glass Card": "card",
                "Wallpaper Vertical HUD": "hud",
                "Compact Glass Pill": "pill",
                "GPT Floating Dot": "dot",
            }
            place_map = {
                "Live on Wallpaper (Win+D safe)": "wallpaper",
                "Floating Always on Top": "floating",
                "Desktop Bottom Layer": "bottom",
            }
            frost_map = {
                "Balanced Liquid Glass": "balanced",
                "Bright Frost Glass": "light",
                "Deep Obsidian Glass": "midnight",
            }
            picked_skin_lbl = st.selectbox("Widget style", list(skin_map.keys()), key="widget_skin_sel")
            picked_place_lbl = st.selectbox("Desktop layer", list(place_map.keys()), key="widget_place_sel")
            picked_frost_lbl = st.selectbox("Glass material", list(frost_map.keys()), key="widget_frost_sel")

            widget_cfg = {
                "city": city_title,
                "pinned_cities": st.session_state.pinned_cities,
                "skin": skin_map[picked_skin_lbl],
                "expanded_skin": skin_map[picked_skin_lbl] if skin_map[picked_skin_lbl] in ("card", "hud") else "card",
                "placement": place_map[picked_place_lbl],
                "frost": frost_map[picked_frost_lbl],
                "temp_unit": temp_unit,
                "wind_unit": wind_unit,
            }

            st.markdown("**1-Click Floating Widget (No install needed)**")
            render_web_popout_widget_button(
                current=current_data,
                hourly_df=hourly_df,
                daily_df=daily_df,
                temp_unit=temp_unit,
                wind_unit=wind_unit,
                skin=skin_map[picked_skin_lbl],
                aqi_value=aqi_val,
            )

            if sys.platform == "win32":
                if st.button(
                    "Launch on Windows wallpaper",
                    type="secondary",
                    icon=":material/desktop_windows:",
                    width="stretch",
                    key="launch_win_widget_btn",
                ):
                    v2_dir = Path(__file__).resolve().parent
                    state_path = v2_dir / ".widget_state.json"
                    existing: dict[str, Any] = {}
                    if state_path.exists():
                        try:
                            existing = json.loads(state_path.read_text(encoding="utf-8"))
                        except Exception:
                            existing = {}
                    existing.update(widget_cfg)
                    state_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")

                    pyw = v2_dir / "myenv" / "Scripts" / "pythonw.exe"
                    py_exe = pyw if pyw.exists() else Path(sys.executable)
                    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    subprocess.Popen(
                        [str(py_exe), str(v2_dir / "desktop_widget.py")],
                        cwd=str(v2_dir),
                        creationflags=flags,
                    )
                    st.success("Launched Windows Liquid Glass widget! Right-click the widget anytime to customize.")
                st.caption("Or double-click `v2/Launch Weather Widget.vbs` for silent wallpaper startup.")
            else:
                st.caption(
                    "Works instantly in Chrome/Edge via Always-on-Top Picture-in-Picture, "
                    "or install via browser **⋮ → Install page as app**."
                )
                bat_installer = (
                    "@echo off\r\n"
                    "set \"DIR=%LOCALAPPDATA%\\AtmosphereWeatherWidget\"\r\n"
                    "if not exist \"%DIR%\" mkdir \"%DIR%\"\r\n"
                    "cd /d \"%DIR%\"\r\n"
                    "where python >nul 2>&1 || winget install --id Python.Python.3.13 -e --source winget\r\n"
                    "powershell -Command \"Invoke-WebRequest 'https://raw.githubusercontent.com/hitgoyani/Weather/main/v2/desktop_widget.py' -OutFile 'desktop_widget.py'\"\r\n"
                    "if not exist myenv python -m venv myenv\r\n"
                    ".\\myenv\\Scripts\\python.exe -m pip install -q requests pillow numpy\r\n"
                    "start \"\" \".\\myenv\\Scripts\\pythonw.exe\" \"desktop_widget.py\"\r\n"
                )
                st.download_button(
                    "Download 1-Click Windows Wallpaper Installer (.bat)",
                    data=bat_installer.encode("utf-8"),
                    file_name="Install-Atmosphere-Widget.bat",
                    mime="text/plain",
                    icon=":material/download:",
                    width="stretch",
                )

        with w_cols[1].container(border=True, height="stretch"):
            render_widget_studio_preview(
                current=current_data,
                hourly_df=hourly_df,
                daily_df=daily_df,
                temp_unit=temp_unit,
                wind_unit=wind_unit,
                skin=skin_map[picked_skin_lbl],
                frost=frost_map[picked_frost_lbl],
                aqi_value=aqi_val,
            )

if tab_data.open:
    with tab_data:
        st.subheader("Forecast dataset & export", icon=":material/download:")
        if hourly_df.empty:
            st.info("No forecast intervals available.")
        else:
            export_cols = [
                "time_label",
                "condition",
                "description",
                "temp",
                "feels_like",
                "humidity",
                "pressure",
                "clouds",
                "wind_speed",
                "wind_sector",
                "pop_pct",
                "precip_mm",
            ]
            view_df = hourly_df[export_cols].rename(
                columns={
                    "time_label": "Local Time",
                    "condition": "Condition",
                    "description": "Details",
                    "temp": f"Temp ({temp_unit})",
                    "feels_like": f"Feels Like ({temp_unit})",
                    "humidity": "Humidity (%)",
                    "pressure": "Pressure (hPa)",
                    "clouds": "Clouds (%)",
                    "wind_speed": f"Wind ({wind_unit})",
                    "wind_sector": "Wind Dir",
                    "pop_pct": "Rain Chance (%)",
                    "precip_mm": "Rain Volume (mm)",
                }
            )
            st.dataframe(
                view_df,
                hide_index=True,
                width="stretch",
                alt=f"40-interval 5-day forecast table for {city_title}",
            )
            with st.container(horizontal=True):
                st.download_button(
                    "Download forecast CSV",
                    data=view_df.to_csv(index=False).encode("utf-8"),
                    file_name=f"{city_title.lower().replace(' ', '_')}_forecast.csv",
                    mime="text/csv",
                    icon=":material/csv:",
                )
                st.download_button(
                    "Download current JSON",
                    data=json.dumps(current_data, indent=2).encode("utf-8"),
                    file_name=f"{city_title.lower().replace(' ', '_')}_current.json",
                    mime="application/json",
                    icon=":material/code:",
                )
