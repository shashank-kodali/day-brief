import requests
import json

def main():

    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude" : 12.82,
        "longitude" : 80.04,
        "daily" : ["temperature_2m_mean", "precipitation_probability_mean","rain_sum",],
        "forecast_days" : 1,
        "timezone" : "auto"
    }

    response = requests.get(url, params)
    data = response.json()

    print(f"Potheri: {data["daily"]["temperature_2m_mean"][0]}°C, {data["daily"]["precipitation_probability_mean"][0]}% chance of rain")

if __name__ == "__main__":
    main()