# Atmosphere · Weather Intelligence v2.0

Standalone 3D weather intelligence dashboard built with **Streamlit**, **Three.js WebGL**, **Bas Milius Meteocons**, **Apache ECharts**, **PyDeck 3D Radar**, and a native **Windows 11 Liquid Glass Desktop Widget**.

## Setup & Run Dashboard
```powershell
cd v2
python -m venv myenv
.\myenv\Scripts\python.exe -m pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # add OPENWEATHER_API_KEY
.\myenv\Scripts\python.exe -m streamlit run app.py
```

## Windows Liquid Glass & GPT-Dot Desktop Widget
Run silently on your Windows desktop/wallpaper (zero extra installs):
- Double-click `Launch Weather Widget.vbs` (or `Launch Weather Widget.bat`)
- Or launch from PowerShell: `.\myenv\Scripts\pythonw.exe desktop_widget.py`
- Right-click the widget to switch styles (**Liquid Glass Card**, **Wallpaper Vertical HUD**, **Compact Pill**, **GPT Floating Dot**), placement (**Live on Wallpaper**, **Floating Always on Top**, **Desktop Bottom**), cities, or glass frost level.
