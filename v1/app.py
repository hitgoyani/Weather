import os
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))
API_KEY = os.getenv('WEATHER_API_KEY')

st.set_page_config(page_title='Weather app', page_icon='🌤️')
st.title('🌤️ Weather app')
st.write('Enter the name to get the weather of that city:')

if not API_KEY:
    st.error('API key not found in .env')
    st.stop()

city=st.text_input('City name')

API_URL = 'https://api.openweathermap.org/data/2.5/weather'

if(st.button('fetch Weather info')):
    response = requests.get(API_URL, params={'q': city, 'appid': API_KEY, 'units': 'metric'}, timeout=10)
    if(response.status_code==200):
        data = response.json()

        # fetch the weather details in variable
        temprature = data['main']['temp']
        humidity=data['main']['humidity']
        wind_speed = data['wind']['speed']
        weather_type=data['weather'][0]['main']
        city = data['name']
        country = data['sys']['country']

        st.success('Weather data fetched!')
        st.subheader(f'📍 Weather of {city}, {country}')

        col1, col2 = st.columns(2)
        col1.metric('🌡️ Temperature', f'{temprature}°C', border=True)
        col2.metric('💧 Humidity', f'{humidity}%', border=True)
        col1.metric('💨 Wind Speed', f'{wind_speed} m/s', border=True)
        col2.metric('☁️ Condition', weather_type, border=True)
    else:
        st.error('City Name is Invalid')
