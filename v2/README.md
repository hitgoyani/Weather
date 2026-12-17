# Atmosphere · Weather Intelligence v2.0

Standalone 3D weather intelligence dashboard built with **Streamlit**, **Three.js WebGL**, **Bas Milius Meteocons**, **Apache ECharts**, and **PyDeck 3D Radar** using free-tier APIs.

## Setup & Run
```powershell
cd v2
python -m venv myenv
.\myenv\Scripts\python.exe -m pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # add OPENWEATHER_API_KEY
.\myenv\Scripts\python.exe -m streamlit run app.py
```
