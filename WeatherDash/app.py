from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import HTMLResponse
from pathlib import Path
import requests
from google.cloud import bigquery
from datetime import datetime

app = FastAPI()

CITY_NAME = "San Marcos"
PROJECT_ID = "cs-cloud-fileccia"
DATASET = "weather_data"
TABLE = "weather_records"
TABLE_ID = f"{PROJECT_ID}.{DATASET}.{TABLE}"

def geocode_city(city_name: str):
    url = "https://geocoding-api.open-meteo.com/v1/search"
    params = {"name": city_name, "count": 1}
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results")
    if not results:
        raise ValueError(f"City '{city_name}' not found")
    first = results[0]
    lat = first["latitude"]
    lon = first["longitude"]
    norm_name = first.get("name", city_name)
    return lat, lon, norm_name

def fetch_weather_with_humidity(lat: float, lon: float):
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&current_weather=true"
        "&hourly=relativehumidity_2m"
        "&forecast_days=1"
    )
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    payload = resp.json()

    current = payload["current_weather"]
    temperature_c = float(current["temperature"])

    windspeed_mps = float(current["windspeed"])
    windspeed_mph = windspeed_mps * 2.23694
    winddirection = float(current.get("winddirection", 0.0))

    humidity = 0.0
    hourly = payload.get("hourly", {})
    hour_times = hourly.get("time") or []
    rh_values = hourly.get("relativehumidity_2m") or []
    current_time_str = current.get("time")

    if hour_times and rh_values and len(hour_times) == len(rh_values) and current_time_str:
        try:
            idx = hour_times.index(current_time_str)
        except ValueError:
            from datetime import datetime
            def parse_iso(t: str):
                return datetime.fromisoformat(t.replace("Z", "+00:00"))
            current_dt = parse_iso(current_time_str)
            idx = min(
                range(len(hour_times)),
                key=lambda i: abs(parse_iso(hour_times[i]) - current_dt),
            )
        humidity = float(rh_values[idx])

    return temperature_c, humidity, windspeed_mph, winddirection

@app.get("/collect")
def collect_weather():
    bq = bigquery.Client()
    query = f"SELECT DISTINCT city FROM `{TABLE_ID}` WHERE city IS NOT NULL"
    city_rows = bq.query(query).result()
    cities = [row.city for row in city_rows]
    if not cities:
        cities = [CITY_NAME]

    rows_to_insert = []

    for city_name in cities:
        try:
            lat, lon, norm_name = geocode_city(city_name)
            temperature_c, humidity, windspeed, winddirection = fetch_weather_with_humidity(lat, lon)
            ts_utc = datetime.utcnow()
            rows_to_insert.append({
                "city": norm_name,
                "temperature": temperature_c,
                "humidity": humidity,
                "timestamp": ts_utc.isoformat()
            })
        except:
            pass

    if not rows_to_insert:
        return {"status": "no_data_collected", "cities": cities}

    errors = bq.insert_rows_json(TABLE_ID, rows_to_insert)
    if errors:
        return {"status": "error", "errors": errors}

    return {
        "status": "ok",
        "inserted_count": len(rows_to_insert),
        "cities": [row["city"] for row in rows_to_insert],
    }

@app.get("/collect_city")
def collect_for_city(name: str = Query(..., min_length=1, max_length=100)):
    try:
        lat, lon, norm_name = geocode_city(name)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    try:
        temperature_c, humidity, windspeed, winddirection = fetch_weather_with_humidity(lat, lon)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    ts_utc = datetime.utcnow()

    bq = bigquery.Client()
    rows = [{
        "city": norm_name,
        "temperature": temperature_c,
        "humidity": humidity,
        "timestamp": ts_utc.isoformat()
    }]

    errors = bq.insert_rows_json(TABLE_ID, rows)
    if errors:
        raise HTTPException(status_code=500, detail=str(errors))

    return {
        "status": "ok",
        "city": norm_name,
        "lat": lat,
        "lon": lon,
        "temperature": temperature_c,
        "humidity": humidity,
        "windspeed": windspeed,
        "winddirection": winddirection,
        "timestamp": ts_utc.isoformat(),
    }

@app.get("/wind")
def get_wind(city: str = Query(..., min_length=1, max_length=100)):
    try:
        lat, lon, norm_name = geocode_city(city)
        _, _, windspeed, winddirection = fetch_weather_with_humidity(lat, lon)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return {
        "status": "ok",
        "city": norm_name,
        "windspeed": windspeed,
        "winddirection": winddirection
    }

@app.get("/data")
def get_recent_data(limit: int = 200):
    client = bigquery.Client()
    query = f"""
        SELECT timestamp, temperature, humidity, city
        FROM `{TABLE_ID}`
        ORDER BY timestamp DESC
        LIMIT @limit
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("limit", "INT64", limit)]
    )
    rows = client.query(query, job_config=job_config).result()

    points = []
    for row in rows:
        points.append({
            "timestamp": row.timestamp.isoformat() if row.timestamp else None,
            "temperature": row.temperature,
            "humidity": row.humidity,
            "city": row.city,
        })

    points.reverse()
    return {"points": points}

@app.get("/", response_class=HTMLResponse)
def serve_index():
    return Path("index.html").read_text(encoding="utf-8")
