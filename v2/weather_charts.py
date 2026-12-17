"""Apache ECharts 6.1 weather visualizations and 3D PyDeck weather radar maps."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pydeck as pdk
import streamlit as st

from weather_api import AQI_LABELS, COMPASS_8, convert_temp, convert_wind, format_local_dt

RADAR_LAYERS = {
    "Precipitation Radar": "precipitation_new",
    "Cloud Cover": "clouds_new",
    "Temperature Heatmap": "temp_new",
    "Wind Speed": "wind_new",
    "Sea-Level Pressure": "pressure_new",
}


def render_hourly_combo_chart(
    hourly_df: pd.DataFrame, temp_unit: str, chart_height: int = 350
) -> None:
    """Render interactive 5-day / 3-hour temperature, feels-like, and rain chance chart."""
    if hourly_df.empty:
        st.info("No hourly forecast data available.")
        return

    chart_df = hourly_df[["time_label", "temp", "feels_like", "pop_pct"]].rename(
        columns={
            "time_label": "Time",
            "temp": f"Temperature ({temp_unit})",
            "feels_like": f"Feels Like ({temp_unit})",
            "pop_pct": "Rain Chance (%)",
        }
    )

    temp_col = f"Temperature ({temp_unit})"
    feels_col = f"Feels Like ({temp_unit})"

    option: dict[str, Any] = {
        "legend": {"top": 0},
        "tooltip": {"trigger": "axis"},
        "grid": {"top": 48, "left": 50, "right": 50, "bottom": 70},
        "dataZoom": [
            {"type": "inside", "start": 0, "end": 100},
            {"type": "slider", "start": 0, "end": 100, "height": 22, "bottom": 8},
        ],
        "dataset": {"source": chart_df},
        "xAxis": {"type": "category", "axisLabel": {"rotate": 25}},
        "yAxis": [
            {
                "type": "value",
                "name": temp_unit,
                "scale": True,
                "axisLabel": {"formatter": f"{{value}} {temp_unit}"},
            },
            {
                "type": "value",
                "name": "Rain %",
                "min": 0,
                "max": 100,
                "axisLabel": {"formatter": "{value}%"},
                "splitLine": {"show": False},
            },
        ],
        "series": [
            {
                "type": "bar",
                "name": "Rain Chance (%)",
                "yAxisIndex": 1,
                "encode": {"x": "Time", "y": "Rain Chance (%)"},
                "itemStyle": {"color": "rgba(56, 189, 248, 0.35)"},
                "tooltip": {"valueFormatter": "%.0f%%"},
            },
            {
                "type": "line",
                "name": temp_col,
                "smooth": True,
                "showSymbol": False,
                "encode": {"x": "Time", "y": temp_col},
                "itemStyle": {"color": "#f97316"},
                "lineStyle": {"width": 3, "color": "#f97316"},
                "areaStyle": {
                    "color": {
                        "type": "linear",
                        "x": 0,
                        "y": 0,
                        "x2": 0,
                        "y2": 1,
                        "colorStops": [
                            {"offset": 0, "color": "rgba(249, 115, 22, 0.38)"},
                            {"offset": 1, "color": "rgba(249, 115, 22, 0.02)"},
                        ],
                    }
                },
                "markPoint": {"data": [{"type": "max", "name": "Peak"}, {"type": "min", "name": "Low"}]},
                "tooltip": {"valueFormatter": f"%.1f {temp_unit}"},
            },
            {
                "type": "line",
                "name": feels_col,
                "smooth": True,
                "showSymbol": False,
                "encode": {"x": "Time", "y": feels_col},
                "itemStyle": {"color": "#94a3b8"},
                "lineStyle": {"width": 2, "type": "dashed", "color": "#94a3b8"},
                "tooltip": {"valueFormatter": f"%.1f {temp_unit}"},
            },
        ],
    }

    peak_temp = chart_df[temp_col].max()
    peak_rain = chart_df["Rain Chance (%)"].max()
    st.echarts_chart(
        option,
        height=chart_height,
        alt=f"Forecast temperature peaking at {peak_temp:.1f}{temp_unit} and rain chance up to {peak_rain}%",
    )


def render_daily_range_chart(
    daily_df: pd.DataFrame, temp_unit: str, chart_height: int = 310
) -> None:
    """Render floating temperature high/low range bars across the 5-day forecast."""
    if daily_df.empty:
        return

    range_df = daily_df[["day_label", "low", "range", "high"]].copy()
    option: dict[str, Any] = {
        "dataset": {"source": range_df},
        "tooltip": {"trigger": "axis", "valueFormatter": f"%.1f {temp_unit}"},
        "grid": {"top": 28, "left": 50, "right": 20, "bottom": 32},
        "xAxis": {"type": "category"},
        "yAxis": {
            "type": "value",
            "scale": True,
            "axisLabel": {"formatter": f"{{value}} {temp_unit}"},
        },
        "series": [
            {
                "type": "bar",
                "stack": "temp_range",
                "stackStrategy": "all",
                "encode": {"x": "day_label", "y": "low"},
                "itemStyle": {"opacity": 0},
                "tooltip": {"show": False},
                "silent": True,
            },
            {
                "type": "bar",
                "name": "Daily Range",
                "stack": "temp_range",
                "stackStrategy": "all",
                "barWidth": "44%",
                "encode": {"x": "day_label", "y": "range", "tooltip": ["high", "low"]},
                "itemStyle": {
                    "borderRadius": 6,
                    "color": {
                        "type": "linear",
                        "x": 0,
                        "y": 0,
                        "x2": 0,
                        "y2": 1,
                        "colorStops": [
                            {"offset": 0, "color": "#fb923c"},
                            {"offset": 1, "color": "#38bdf8"},
                        ],
                    },
                },
                "label": {"show": True, "position": "top", "formatter": f"{{@high}}{temp_unit}"},
            },
        ],
    }

    st.echarts_chart(
        option,
        height=chart_height,
        alt=f"Five-day high and low temperature range from {range_df['low'].min()}{temp_unit} to {range_df['high'].max()}{temp_unit}",
    )


def render_wind_rose_chart(
    hourly_df: pd.DataFrame, wind_unit: str, chart_height: int = 310
) -> None:
    """Render polar wind rose aggregating forecast wind speeds across 8 compass directions."""
    if hourly_df.empty:
        return

    grouped = (
        hourly_df.groupby("wind_sector", observed=True)["wind_speed"]
        .agg(avg="mean", peak="max", count="count")
        .reindex(COMPASS_8, fill_value=0)
        .reset_index()
        .rename(columns={"wind_sector": "Direction"})
    )
    grouped["avg"] = grouped["avg"].round(1)
    grouped["peak"] = grouped["peak"].round(1)

    option: dict[str, Any] = {
        "legend": {"bottom": 0},
        "tooltip": {"trigger": "item"},
        "polar": {"center": ["50%", "46%"], "radius": "66%"},
        "angleAxis": {"type": "category", "data": COMPASS_8, "startAngle": 90},
        "radiusAxis": {"axisLabel": {"formatter": f"{{value}} {wind_unit}"}},
        "dataset": {"source": grouped},
        "series": [
            {
                "type": "bar",
                "coordinateSystem": "polar",
                "name": f"Avg Wind ({wind_unit})",
                "encode": {"angle": "Direction", "radius": "avg"},
                "itemStyle": {"color": "#0ea5e9"},
                "tooltip": {"valueFormatter": f"%.1f {wind_unit}"},
            },
            {
                "type": "bar",
                "coordinateSystem": "polar",
                "name": f"Peak Wind ({wind_unit})",
                "encode": {"angle": "Direction", "radius": "peak"},
                "itemStyle": {"color": "rgba(56, 189, 248, 0.35)"},
                "tooltip": {"valueFormatter": f"%.1f {wind_unit}"},
            },
        ],
    }

    dominant = grouped.loc[grouped["count"].idxmax(), "Direction"]
    st.echarts_chart(
        option,
        height=chart_height,
        alt=f"Wind compass rose across 8 directions, most frequent from {dominant}",
    )


def render_pressure_clouds_chart(hourly_df: pd.DataFrame, chart_height: int = 300) -> None:
    """Render atmospheric pressure and cloud cover forecast trend."""
    if hourly_df.empty:
        return

    df = hourly_df[["time_label", "pressure", "clouds", "humidity"]].rename(
        columns={
            "time_label": "Time",
            "pressure": "Pressure (hPa)",
            "clouds": "Cloud Cover (%)",
            "humidity": "Humidity (%)",
        }
    )

    option: dict[str, Any] = {
        "legend": {"top": 0},
        "tooltip": {"trigger": "axis"},
        "grid": {"top": 42, "left": 56, "right": 46, "bottom": 36},
        "dataset": {"source": df},
        "xAxis": {"type": "category", "axisLabel": {"rotate": 20}},
        "yAxis": [
            {
                "type": "value",
                "name": "hPa",
                "scale": True,
                "axisLabel": {"formatter": "{value}"},
            },
            {
                "type": "value",
                "name": "%",
                "min": 0,
                "max": 100,
                "splitLine": {"show": False},
                "axisLabel": {"formatter": "{value}%"},
            },
        ],
        "series": [
            {
                "type": "line",
                "name": "Pressure (hPa)",
                "smooth": True,
                "showSymbol": False,
                "encode": {"x": "Time", "y": "Pressure (hPa)"},
                "itemStyle": {"color": "#a78bfa"},
                "lineStyle": {"width": 2.5, "color": "#a78bfa"},
                "tooltip": {"valueFormatter": "%.0f hPa"},
            },
            {
                "type": "line",
                "name": "Cloud Cover (%)",
                "yAxisIndex": 1,
                "smooth": True,
                "showSymbol": False,
                "encode": {"x": "Time", "y": "Cloud Cover (%)"},
                "itemStyle": {"color": "#38bdf8"},
                "areaStyle": {"color": "rgba(56, 189, 248, 0.16)"},
                "tooltip": {"valueFormatter": "%.0f%%"},
            },
            {
                "type": "line",
                "name": "Humidity (%)",
                "yAxisIndex": 1,
                "smooth": True,
                "showSymbol": False,
                "encode": {"x": "Time", "y": "Humidity (%)"},
                "itemStyle": {"color": "#2dd4bf"},
                "lineStyle": {"type": "dashed", "width": 2, "color": "#2dd4bf"},
                "tooltip": {"valueFormatter": "%.0f%%"},
            },
        ],
    }

    st.echarts_chart(
        option,
        height=chart_height,
        alt=f"Forecast pressure ({df['Pressure (hPa)'].min()} to {df['Pressure (hPa)'].max()} hPa), cloud cover, and humidity",
    )


def render_aqi_section(air_data: dict[str, Any], tz_offset_sec: int) -> None:
    """Render live AQI gauge, gas/particulate breakdown, and 4-day AQI forecast."""
    cur = air_data.get("current")
    if not cur or not cur.get("list"):
        st.info("Air pollution data unavailable for this location.")
        return

    entry = cur["list"][0]
    aqi = int(entry.get("main", {}).get("aqi", 1))
    comp = entry.get("components", {})
    aqi_name, aqi_color, aqi_desc = AQI_LABELS.get(aqi, ("Unknown", "gray", ""))

    col_g, col_b = st.columns([1, 2])
    with col_g.container(border=True, height="stretch"):
        st.subheader("Air quality index", icon=":material/air:")
        st.badge(f"AQI {aqi}/5 · {aqi_name}", color=aqi_color)
        st.caption(aqi_desc)

        gauge_opt: dict[str, Any] = {
            "series": [
                {
                    "type": "gauge",
                    "min": 1,
                    "max": 5,
                    "splitNumber": 4,
                    "startAngle": 205,
                    "endAngle": -25,
                    "radius": "90%",
                    "center": ["50%", "56%"],
                    "axisLine": {
                        "lineStyle": {
                            "width": 14,
                            "color": [
                                [0.25, "#22c55e"],
                                [0.50, "#38bdf8"],
                                [0.75, "#facc15"],
                                [0.90, "#f97316"],
                                [1.0, "#ef4444"],
                            ],
                        }
                    },
                    "axisTick": {"distance": -14, "length": 5},
                    "splitLine": {"distance": -14, "length": 14},
                    "axisLabel": {"distance": 18, "fontSize": 11},
                    "pointer": {"width": 5, "length": "58%"},
                    "title": {"offsetCenter": [0, "66%"], "fontSize": 13},
                    "detail": {
                        "valueAnimation": True,
                        "formatter": "{value} / 5",
                        "offsetCenter": [0, "38%"],
                        "fontSize": 22,
                    },
                    "data": [{"value": aqi, "name": aqi_name}],
                }
            ]
        }
        st.echarts_chart(
            gauge_opt,
            height=245,
            alt=f"Air quality index gauge at {aqi} out of 5 ({aqi_name})",
        )

    with col_b.container(border=True, height="stretch"):
        st.subheader("Pollutant concentrations (μg/m³)", icon=":material/science:")
        pollutants = pd.DataFrame(
            [
                {"Pollutant": "PM2.5", "Concentration": round(float(comp.get("pm2_5", 0)), 1)},
                {"Pollutant": "PM10", "Concentration": round(float(comp.get("pm10", 0)), 1)},
                {"Pollutant": "O₃ (Ozone)", "Concentration": round(float(comp.get("o3", 0)), 1)},
                {"Pollutant": "NO₂", "Concentration": round(float(comp.get("no2", 0)), 1)},
                {"Pollutant": "SO₂", "Concentration": round(float(comp.get("so2", 0)), 1)},
            ]
        )
        bar_opt: dict[str, Any] = {
            "dataset": {"source": pollutants},
            "tooltip": {"trigger": "axis", "valueFormatter": "%.1f μg/m³"},
            "grid": {"top": 10, "left": 86, "right": 42, "bottom": 20},
            "xAxis": {"type": "value"},
            "yAxis": {"type": "category", "inverse": True},
            "visualMap": {
                "show": False,
                "dimension": 1,
                "pieces": [
                    {"lte": 25, "color": "#22c55e"},
                    {"gt": 25, "lte": 60, "color": "#38bdf8"},
                    {"gt": 60, "lte": 110, "color": "#f97316"},
                    {"gt": 110, "color": "#ef4444"},
                ],
            },
            "series": [
                {
                    "type": "bar",
                    "encode": {"x": "Concentration", "y": "Pollutant"},
                    "label": {"show": True, "position": "right", "formatter": "{@Concentration}"},
                }
            ],
        }
        st.echarts_chart(
            bar_opt,
            height=215,
            alt=f"Pollutant concentrations led by PM2.5 at {pollutants.iloc[0]['Concentration']} micrograms per cubic meter",
        )
        co_val = round(float(comp.get("co", 0)), 1)
        nh3_val = round(float(comp.get("nh3", 0)), 1)
        no_val = round(float(comp.get("no", 0)), 1)
        st.caption(f"Trace gases — **CO:** {co_val} μg/m³ · **NO:** {no_val} μg/m³ · **NH₃:** {nh3_val} μg/m³")

    # 4-Day AQI & PM2.5 Forecast
    fc = air_data.get("forecast")
    if fc and fc.get("list"):
        rows = []
        for item in fc["list"][::3]:
            dt_local = format_local_dt(int(item["dt"]), tz_offset_sec)
            c = item.get("components", {})
            rows.append(
                {
                    "Time": dt_local.strftime("%a %H:%M"),
                    "PM2.5": round(float(c.get("pm2_5", 0)), 1),
                    "PM10": round(float(c.get("pm10", 0)), 1),
                }
            )
        fc_df = pd.DataFrame(rows)
        if not fc_df.empty:
            with st.container(border=True):
                st.subheader("4-day particulate forecast", icon=":material/timeline:")
                st.echarts_chart(
                    {
                        "legend": {"top": 0},
                        "tooltip": {"trigger": "axis", "valueFormatter": "%.1f μg/m³"},
                        "grid": {"top": 38, "left": 46, "right": 20, "bottom": 34},
                        "dataset": {"source": fc_df},
                        "xAxis": {"type": "category", "axisLabel": {"rotate": 20}},
                        "yAxis": {"type": "value"},
                        "series": [
                            {
                                "type": "line",
                                "name": "PM2.5",
                                "smooth": True,
                                "showSymbol": False,
                                "itemStyle": {"color": "#fb923c"},
                                "areaStyle": {"color": "rgba(251, 146, 60, 0.2)"},
                            },
                            {
                                "type": "line",
                                "name": "PM10",
                                "smooth": True,
                                "showSymbol": False,
                                "itemStyle": {"color": "#38bdf8"},
                            },
                        ],
                    },
                    height=260,
                    alt=f"Four-day PM2.5 and PM10 particulate forecast up to {fc_df['PM2.5'].max()} micrograms per cubic meter",
                )


def render_uv_section(uv_data: dict[str, Any] | None) -> None:
    """Render hourly UV Index curve color-graded by WHO risk bands from Open-Meteo."""
    if not uv_data or "hourly" not in uv_data:
        st.info("Hourly UV forecast unavailable right now.")
        return

    hourly = uv_data["hourly"]
    times = hourly.get("time", [])[:48]
    uv_vals = hourly.get("uv_index", [])[:48]
    clear_vals = hourly.get("uv_index_clear_sky", [])[:48]
    if not times or not uv_vals:
        return

    df = pd.DataFrame(
        {
            "Time": [t.replace("T", " ")[5:] for t in times],
            "UV Index": uv_vals,
            "Clear Sky UV": clear_vals if len(clear_vals) == len(times) else uv_vals,
        }
    )

    with st.container(border=True):
        st.subheader("48-hour UV index curve", icon=":material/wb_sunny:")
        st.echarts_chart(
            {
                "legend": {"top": 0},
                "tooltip": {"trigger": "axis", "valueFormatter": "%.1f"},
                "grid": {"top": 38, "left": 42, "right": 22, "bottom": 38},
                "dataset": {"source": df},
                "xAxis": {"type": "category", "axisLabel": {"rotate": 25}},
                "yAxis": {"type": "value", "min": 0, "max": max(11, round(float(df["UV Index"].max()) + 1))},
                "visualMap": {
                    "show": False,
                    "seriesIndex": 0,
                    "pieces": [
                        {"lte": 2.9, "color": "#22c55e"},
                        {"gt": 2.9, "lte": 5.9, "color": "#eab308"},
                        {"gt": 5.9, "lte": 7.9, "color": "#f97316"},
                        {"gt": 7.9, "lte": 10.9, "color": "#ef4444"},
                        {"gt": 10.9, "color": "#a855f7"},
                    ],
                },
                "series": [
                    {
                        "type": "line",
                        "name": "UV Index",
                        "smooth": True,
                        "showSymbol": False,
                        "lineStyle": {"width": 3},
                        "areaStyle": {"opacity": 0.22},
                        "markLine": {"data": [{"yAxis": 6, "name": "High UV (6+)"}], "silent": True},
                    },
                    {
                        "type": "line",
                        "name": "Clear Sky UV",
                        "smooth": True,
                        "showSymbol": False,
                        "itemStyle": {"color": "#94a3b8"},
                        "lineStyle": {"type": "dashed", "width": 1.5, "color": "#94a3b8"},
                    },
                ],
            },
            height=265,
            alt=f"48-hour UV index forecast peaking at {df['UV Index'].max():.1f}",
        )


def render_3d_radar_map(
    lat: float,
    lon: float,
    city_only: str,
    country_code: str,
    temp_disp: float,
    temp_unit: str,
    wind_disp: float,
    wind_unit: str,
    condition: str,
    api_key: str,
    layer_label: str,
    compare_snapshots: list[dict[str, Any]] | None = None,
    global_view: bool = False,
) -> None:
    """Render an interactive 3D PyDeck weather radar with OWM tile overlays, 3D columns & arcs."""
    layer_code = RADAR_LAYERS.get(layer_label, "precipitation_new")
    tile_url = f"https://tile.openweathermap.org/map/{layer_code}/{{z}}/{{x}}/{{y}}.png?appid={api_key}"

    active_label = f"{city_only}, {country_code}" if country_code else city_only
    points: list[dict[str, Any]] = [
        {
            "city": active_label,
            "lat": lat,
            "lon": lon,
            "temp": temp_disp,
            "wind": wind_disp,
            "condition": condition,
            "elevation": max(15.0, float(abs(temp_disp)) + 18.0),
            "r": 56,
            "g": 189,
            "b": 248,
        }
    ]
    arcs: list[dict[str, Any]] = []

    if compare_snapshots:
        for snap in compare_snapshots:
            s_lat = snap.get("lat")
            s_lon = snap.get("lon")
            if s_lat is None or s_lon is None:
                continue
            # Avoid duplicating the active city
            if abs(float(s_lat) - lat) < 0.08 and abs(float(s_lon) - lon) < 0.08:
                continue
            t_val = convert_temp(float(snap["temp_c"]), temp_unit)
            w_val = convert_wind(float(snap["wind_ms"]), wind_unit)
            target_label = f"{snap['city']}, {snap['country']}" if snap.get("country") else snap["city"]
            points.append(
                {
                    "city": target_label,
                    "lat": float(s_lat),
                    "lon": float(s_lon),
                    "temp": t_val,
                    "wind": w_val,
                    "condition": snap["condition"],
                    "elevation": max(15.0, float(abs(t_val)) + 18.0),
                    "r": 251,
                    "g": 146,
                    "b": 60,
                }
            )
            if global_view:
                arcs.append(
                    {
                        "from_lon": lon,
                        "from_lat": lat,
                        "to_lon": float(s_lon),
                        "to_lat": float(s_lat),
                        "city": target_label,
                        "temp": t_val,
                        "wind": w_val,
                        "condition": snap["condition"],
                    }
                )

    df = pd.DataFrame(points)
    layers: list[pdk.Layer] = [
        pdk.Layer(
            "TileLayer",
            id="owm-radar-tiles",
            data=tile_url,
            min_zoom=0,
            max_zoom=18,
            opacity=0.72,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            id="active-beacon",
            data=df.iloc[[0]],
            get_position="[lon, lat]",
            get_radius=240000 if global_view else 32000,
            get_fill_color="[56, 189, 248, 45]",
            get_line_color="[56, 189, 248, 220]",
            stroked=True,
            line_width_min_pixels=2,
        ),
        pdk.Layer(
            "ColumnLayer",
            id="weather-columns",
            data=df,
            get_position="[lon, lat]",
            get_elevation="elevation",
            elevation_scale=28000 if global_view else 3800,
            radius=130000 if global_view else 17000,
            get_fill_color="[r, g, b, 215]",
            pickable=True,
            auto_highlight=True,
            extruded=True,
        ),
    ]

    if arcs:
        layers.append(
            pdk.Layer(
                "ArcLayer",
                id="watchlist-arcs",
                data=pd.DataFrame(arcs),
                get_source_position="[from_lon, from_lat]",
                get_target_position="[to_lon, to_lat]",
                get_source_color="[56, 189, 248, 180]",
                get_target_color="[251, 146, 60, 200]",
                get_width=2.5,
                great_circle=True,
            )
        )

    view_state = pdk.ViewState(
        latitude=20.0 if global_view else lat,
        longitude=15.0 if global_view else lon,
        zoom=1.6 if global_view else 5.2,
        pitch=45 if global_view else 54,
        bearing=-12,
    )

    deck = pdk.Deck(
        layers=layers,
        initial_view_state=view_state,
        tooltip={
            "html": (
                f"<b>{{city}}</b><br/>"
                f"Temp: {{temp}}{temp_unit}<br/>"
                f"Wind: {{wind}} {wind_unit}<br/>"
                f"Condition: {{condition}}"
            ),
            "style": {"backgroundColor": "#0f172a", "color": "#f8fafc", "borderRadius": "8px"},
        },
    )

    st.pydeck_chart(
        deck,
        height=480,
        alt=f"3D {layer_label} radar map centered near {active_label}",
    )


def render_city_comparison_chart(
    snapshots: list[dict[str, Any]], temp_unit: str, wind_unit: str
) -> None:
    """Render grouped ECharts bar chart comparing temperature, humidity, and wind across cities."""
    rows = []
    for s in snapshots:
        rows.append(
            {
                "City": f"{s['city']}, {s['country']}",
                f"Temp ({temp_unit})": convert_temp(float(s["temp_c"]), temp_unit),
                f"Feels ({temp_unit})": convert_temp(float(s["feels_like_c"]), temp_unit),
                "Humidity (%)": int(s["humidity"]),
                f"Wind ({wind_unit})": convert_wind(float(s["wind_ms"]), wind_unit),
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return

    t_col = f"Temp ({temp_unit})"
    f_col = f"Feels ({temp_unit})"
    st.echarts_chart(
        {
            "legend": {"top": 0},
            "tooltip": {"trigger": "axis"},
            "grid": {"top": 42, "left": 48, "right": 24, "bottom": 32},
            "dataset": {"source": df[["City", t_col, f_col, "Humidity (%)"]]},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value"},
            "series": [
                {"type": "bar", "name": t_col, "itemStyle": {"color": "#f97316"}},
                {"type": "bar", "name": f_col, "itemStyle": {"color": "#fbbf24"}},
                {"type": "bar", "name": "Humidity (%)", "itemStyle": {"color": "#38bdf8"}},
            ],
        },
        height=320,
        alt=f"Weather comparison across {len(df)} pinned cities",
    )
