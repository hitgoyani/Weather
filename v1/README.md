# Weather App v1 (Learning Edition)

Minimal self-coded Streamlit weather app using `.env` via `python-dotenv`.

## Setup & Run
```powershell
cd v1
python -m venv myenv
.\myenv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env   # then add your WEATHER_API_KEY
.\myenv\Scripts\python.exe -m streamlit run app.py
```
