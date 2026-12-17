# Weather Workspace

Two completely independent, self-contained Streamlit weather projects — each with its own virtual environment, dependencies, and secrets config:

- **[`v1/`](v1/README.md)** — **v1.0** self-coded learning version (`python-dotenv` + `.env`, dedicated `v1/myenv`).
- **[`v2/`](v2/README.md)** — **v2.0** 3D weather intelligence dashboard (`st.secrets`, Three.js 3D atmosphere, ECharts, 3D PyDeck radar, AQI & UV, dedicated `v2/myenv`).

## Quick Run (from `Weather/`)
```powershell
# Run standalone v1:
.\v1\myenv\Scripts\python.exe -m streamlit run v1/app.py

# Run standalone v2:
.\v2\myenv\Scripts\python.exe -m streamlit run v2/app.py
```
