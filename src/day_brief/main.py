import datetime
import time
from collections.abc import Callable
from random import uniform
from typing import Literal

import requests
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

RETRYABLE_STATUS_CODES = [408, 429, 500, 502, 503, 504]


class DailyWeather(BaseModel):
    temp_mean: list[float] = Field(alias="temperature_2m_mean", min_length=1)
    rain_chance: list[float] = Field(
        alias="precipitation_probability_max", min_length=1
    )


class OpenMeteoResponse(BaseModel):
    latitude: float
    longitude: float
    daily: DailyWeather


class Weather(BaseModel):
    temp_mean: float
    rain_chance: float


TopStoriesAdapter = TypeAdapter(list[int])


class HackerNewsItem(BaseModel):
    id: int
    type: Literal["story", "job", "comment", "poll", "pollopt"]
    title: str | None = None
    url: str | None = None
    deleted: bool = False
    dead: bool = False


class ExchangeRate(BaseModel):
    date: datetime.date
    base: str
    quote: str
    rate: float


RatesAdapter = TypeAdapter(list[ExchangeRate])


def main():
    # start_time = time.perf_counter()
    weather_brief = get_weather()
    if weather_brief:
        print(
            f"\nPotheri: {weather_brief.temp_mean}°C with a {weather_brief.rain_chance}% chance of rain"
        )
    else:
        print("Weather data is currently unavailable.")

    print("\n----Todays top stories----")

    stories = get_top_stories()
    if stories:
        for index, story in enumerate(stories, 1):
            url = story.url or "No external URL"
            print(f"\nStory {index}: {story.title}\n   Url: {url}")
    else:
        print("Top stories are currently unavailable.")

    exchange_rate = get_exchange_rate()
    if exchange_rate:
        print(f"\nToday's exchange rate 1 USD = {exchange_rate} INR")
    else:
        print("Exchange data is currently unavailable.")

    # end_time = time.perf_counter()
    # time_taken = end_time - start_time
    # print(f"Original Program time: {time_taken} s") # 4.920567699999992 s


def retry_request(
    request_to_retry: Callable, maximum_attempts: int = 3
) -> requests.Response | None:
    for attempt in range(maximum_attempts):
        is_last_attempt = attempt == maximum_attempts - 1
        try:
            response = request_to_retry()
            response.raise_for_status()
            return response
        except requests.HTTPError as err:
            if err.status_code not in RETRYABLE_STATUS_CODES or is_last_attempt:
                raise
            else:
                time.sleep(2 ** (attempt + 1) + uniform(0, 1))
        except requests.exceptions.Timeout, requests.exceptions.ConnectionError:
            if is_last_attempt:
                raise
            time.sleep(2 ** (attempt + 1) + uniform(0, 1))


def get_weather() -> Weather | None:
    params = {
        "latitude": 12.82,
        "longitude": 80.04,
        "daily": [
            "temperature_2m_mean",
            "precipitation_probability_max",
        ],
        "forecast_days": 1,
        "timezone": "auto",
    }
    try:
        weather_response = requests.get(
            url="https://api.open-meteo.com/v1/forecast", params=params, timeout=10
        )
        weather_response.raise_for_status()
        weather_data = OpenMeteoResponse.model_validate_json(weather_response.content)
        return Weather(
            temp_mean=weather_data.daily.temp_mean[0],
            rain_chance=weather_data.daily.rain_chance[0],
        )
    except requests.exceptions.RequestException as e:
        print(f"Weather request failed: {e}")

    except ValidationError as e:
        print(f"Weather data validation failed: {e}")

    return None


def get_top_stories() -> list[HackerNewsItem] | None:
    stories: list[HackerNewsItem] = []
    try:
        ids_response = requests.get(
            "https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10
        )
        ids_response.raise_for_status()
        ids = TopStoriesAdapter.validate_json(ids_response.content)

    except requests.exceptions.RequestException as err:
        print(f"Hacker News request failed: {err}")
        return None

    except ValidationError as err:
        print(f"Hacker News top stories validation failed: {err}")
        return None

    for item_id in ids[:50]:
        try:
            item_url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
            item_response = requests.get(item_url, timeout=15)
            item_response.raise_for_status()
            item = HackerNewsItem.model_validate_json(item_response.content)

        except (requests.exceptions.RequestException, ValidationError) as err:
            print(f"Skipping item {item_id} due to: {err}")
            continue

        if item.type == "story" and not item.deleted and not item.dead:
            stories.append(item)

        if len(stories) == 5:
            break

    return stories


def get_exchange_rate() -> float | None:
    frankfurter_url = "https://api.frankfurter.dev/v2/rates"
    params = {"base": "USD", "quotes": "INR"}

    try:
        exchange_response = requests.get(frankfurter_url, params=params, timeout=10)
        exchange_response.raise_for_status()
        exchange_rate_details = RatesAdapter.validate_json(exchange_response.content)
        if exchange_rate_details:
            return exchange_rate_details[0].rate
        return None

    except requests.exceptions.RequestException as err:
        print(f"Exchange API request failed: {err}")
        return None

    except ValidationError as err:
        print(f"Exchange rate validation failed: {err}")
        return None


if __name__ == "__main__":
    main()
