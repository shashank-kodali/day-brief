import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from random import uniform
from typing import Literal

import requests
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

RETRYABLE_STATUS_CODES = (408, 429, 500, 502, 503, 504)
MAX_RETRY_AFTER = 60.0
MAX_BACKOFF = 30.0
BASE_DELAY = 0.5

cache_file = Path(__file__).resolve().parents[2] / ".cache" / "brief_cache.json"
cache_file.parent.mkdir(parents=True, exist_ok=True)
# cache_file.write_text("{}",encoding="'utf-8")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
    handlers=[logging.FileHandler("day_brief.log", encoding="utf-8")],
)
logger = logging.getLogger(__name__)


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
    date: date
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


def save_cache(source: str, payload: dict | list) -> None:
    cache: dict = {}
    if cache_file.exists():
        try:
            loaded = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cache = loaded
        except (json.JSONDecodeError, OSError) as err:
            logger.warning("Error while loading saved cache: %s", err)

    cache[source] = {"cached_at": time.time(), "payload": payload}
    cache_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")


def load_cache():
    pass


def retry_request(
    request_to_retry: Callable, maximum_attempts: int = 3
) -> requests.Response:
    for attempt in range(maximum_attempts):
        is_last_attempt = attempt == maximum_attempts - 1
        try:
            response = request_to_retry()
            response.raise_for_status()
            return response
        except requests.HTTPError as err:
            status = err.response.status_code if err.response is not None else "Unknown"
            if (
                err.response is None
                or err.response.status_code not in RETRYABLE_STATUS_CODES
                or is_last_attempt
            ):
                raise
            else:
                retry_after = err.response.headers.get("Retry-After")
                wait_time = back_off_time(attempt, retry_after)
                if wait_time > MAX_RETRY_AFTER:
                    logger.error(
                        "Server requested too long of a wait (%.1fs > %.1fs); Aborting",
                        wait_time,
                        MAX_RETRY_AFTER,
                    )
                    raise
                logger.warning(
                    "HTTP %s in attempt %d/%d; retrying after %.2fs",
                    status,
                    attempt + 1,
                    maximum_attempts,
                    wait_time,
                )
                time.sleep(wait_time)
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
        ) as err:
            if is_last_attempt:
                raise
            wait_time = back_off_time(attempt)

            logger.warning(
                "%s in attempt %d/%d; retrying after %.2fs",
                type(err).__name__,
                attempt + 1,
                maximum_attempts,
                wait_time,
            )
            time.sleep(wait_time)

    raise RuntimeError("retry_request exited loop unexpectedly")


def back_off_time(attempt: int, retry_after: str | None = None) -> float:
    if retry_after is not None:
        cleaned = retry_after.strip()
        if cleaned.isdigit():
            return float(cleaned) + uniform(0, 1.0)

        try:
            retry_dt = parsedate_to_datetime(retry_after)
            if retry_dt.tzinfo is None:
                retry_dt = retry_dt.replace(tzinfo=UTC)

            delay = (retry_dt - datetime.now(UTC)).total_seconds()
            return max(0.0, delay) + uniform(0, 1.0)
        except TypeError, ValueError:
            pass

    safe_attempt = max(0, attempt)
    ceiling = min(MAX_BACKOFF, BASE_DELAY * (2**safe_attempt))
    return uniform(0, ceiling)


def get_weather() -> Weather | None:
    params = {
        "latitude": 12.82,
        "longitude": 80.04,
        "daily": "temperature_2m_mean,precipitation_probability_max",
        "forecast_days": 1,
        "timezone": "auto",
    }
    try:
        logger.info("Fetching weather forecast from Open-Meteo")
        weather_response = retry_request(
            lambda: requests.get(
                url="https://api.open-meteo.com/v1/forecast", params=params, timeout=10
            )
        )
        weather_data = OpenMeteoResponse.model_validate_json(weather_response.content)
        logger.info("Weather forecast fetched successfully")

        return Weather(
            temp_mean=weather_data.daily.temp_mean[0],
            rain_chance=weather_data.daily.rain_chance[0],
        )
    except requests.exceptions.RequestException as e:
        logger.error("Weather request failed: %s", e)

    except ValidationError as e:
        logger.error("Weather data validation failed: %s", e)

    return None


def get_top_stories() -> list[HackerNewsItem] | None:
    stories: list[HackerNewsItem] = []
    try:
        logger.info("Fetching top 5 stories HackerNews")
        ids_response = retry_request(
            lambda: requests.get(
                "https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10
            )
        )
        ids = TopStoriesAdapter.validate_json(ids_response.content)

    except requests.exceptions.RequestException as err:
        logger.error("Hacker News request failed: %s", err)
        return None

    except ValidationError as err:
        logger.error("Hacker News top stories validation failed: %s", err)
        return None

    for item_id in ids[:50]:
        try:
            item_url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
            item_response = requests.get(item_url, timeout=15)
            item_response.raise_for_status()
            item = HackerNewsItem.model_validate_json(item_response.content)

        except (requests.exceptions.RequestException, ValidationError) as err:
            logger.info("Skipping item %d due to: %s", item_id, err)
            continue

        if item.type == "story" and not item.deleted and not item.dead:
            stories.append(item)

        if len(stories) == 5:
            break
    logger.info("Top stories fetched successfully")
    return stories


def get_exchange_rate() -> float | None:
    frankfurter_url = "https://api.frankfurter.dev/v2/rates"
    params = {"base": "USD", "quotes": "INR"}

    try:
        logger.info("Fetching exchange rate from Frank Furter")
        exchange_response = retry_request(
            lambda: requests.get(frankfurter_url, params=params, timeout=10)
        )
        exchange_rate_details = RatesAdapter.validate_json(exchange_response.content)
        if exchange_rate_details:
            logger.info("Exchange rate fetched successfully")
            return exchange_rate_details[0].rate
        return None

    except requests.exceptions.RequestException as err:
        logger.error("Exchange API request failed: %s", err)
        return None

    except ValidationError as err:
        logger.error("Exchange rate validation failed: %s", err)
        return None


if __name__ == "__main__":
    main()
