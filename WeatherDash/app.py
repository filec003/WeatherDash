from fastapi import FastAPI
import requests
from google.cloud import bigquery
from datetime import datetime

app = FastAPI()

CITY_NAME = "San Marcos"
LAT = 33.1434
LON = -117.1661

PROJECT_ID = "cs-cloud-fileccia"
DATASET = "weather_data"
TABLE = "weather_records"
TABLE_ID = f"{PROJECT_ID}.{DATASET}.{TABLE}"

@app.get("/collect")
def collect_weather():
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        f"&current_weather=true"
    )
    resp = requests.get(url)
    resp.raise_for_status()
    payload = resp.json()

    current = payload["current_weather"]
    temperature_c = current["temperature"]          
    windspeed = current["windspeed"]                 
    ts_utc = datetime.utcnow()

    bq = bigquery.Client()
    rows_to_insert = [
        {
            "city": CITY_NAME,
            "temperature": float(temperature_c),
            "humidity": float(windspeed),  
            "timestamp": ts_utc.isoformat()
        }
    ]
    errors = bq.insert_rows_json(TABLE_ID, rows_to_insert)

    if errors:
        return {"status": "error", "errors": errors}

    return {
        "status": "ok",
        "inserted_row": rows_to_insert[0]
    }
