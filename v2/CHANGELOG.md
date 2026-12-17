# Changelog

## [2.0.0] - 2026-12-17
### Added
- **Interactive 3D Atmospheric Hero (Three.js WebGL + Glassmorphism HUD)**: Dynamic sky dome shader adapting to real city day/dawn/sunset/night time, 3D sun/moon orbital positioning, twinkling starfield, volumetric drifting 3D clouds, wind-reactive 3D rain/snow particle systems, thunderstorm lightning flashes, fog wisps, mouse parallax + drag orbit, and animated Bas Milius Meteocons SVG icons.
- **Full Free-Tier Multi-API Engine**:
  - OpenWeatherMap Geocoding (`/geo/1.0/direct`) with city/state/country disambiguation
  - OpenWeatherMap Current Weather (`/data/2.5/weather`)
  - OpenWeatherMap 5-Day / 3-Hour Forecast (`/data/2.5/forecast`)
  - OpenWeatherMap Air Pollution & Forecast (`/data/2.5/air_pollution`, `/air_pollution/forecast`)
  - OpenWeatherMap Weather Map Tiles (`precipitation_new`, `clouds_new`, `temp_new`, `wind_new`, `pressure_new`)
  - Open-Meteo Free Forecast API for live & hourly/daily UV Index and elevation (no extra key required)
- **Apache ECharts 6.1 Analytics**: 5-day temperature/feels-like/precipitation combo chart with zoom slider, 5-day high/low floating range bars, wind compass rose & barometric pressure curve, AQI gauge + pollutant breakdown, and hourly UV risk bands.
- **3D Weather Radar & Global Comparison (`st.pydeck_chart`)**: Live OWM radar tile overlays + 3D extruded `ColumnLayer` across pinned cities.
- **Smart Weather Advisor & Multi-City Watchlist**: Comfort index, dew point, outfit & outdoor guidance, unit switcher (°C/°F, m/s/km/h/mph), URL query-param sync, and CSV/JSON export.
- **Dual Light/Dark Theme & Secrets Management**: Configured via `.streamlit/config.toml` and `.streamlit/secrets.toml`.

## [1.0.0] - 2026-12-17
- Initial simple Streamlit Weather app (`v1/app.py`) fetching current temperature, humidity, wind speed, and weather condition for a city from OpenWeatherMap.
