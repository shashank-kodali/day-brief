import asyncio
import json
import logging
import os
import time
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from random import uniform
from typing import Literal

import httpx
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

RETRYABLE_STATUS_CODES = (408, 429, 500, 502, 503, 504)
MAX_RETRY_AFTER = 60.0
MAX_BACKOFF = 30.0
BASE_DELAY = 0.5

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CACHE_FILE = PROJECT_ROOT / ".cache" / "brief_cache.json"
LOG_FILE = PROJECT_ROOT / "day_brief.log"

logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
    filename=LOG_FILE,
    encoding="utf-8",
)
logger = logging.getLogger(__name__)


class DailyWeather(BaseModel):
    temp_mean: list[float] = Field(alias="temperature_2m_mean", min_length=1)
    rain_chance: list[float] = Field(
        alias="precipitation_probability_max", min_length=1
    )
    rain_sum: list[float] = Field(min_length=1)
    showers_sum: list[float] = Field(min_length=1)


class OpenMeteoResponse(BaseModel):
    latitude: float
    longitude: float
    daily: DailyWeather


class Weather(BaseModel):
    temp_mean: float = Field(allow_inf_nan=False)
    rain_chance: float = Field(ge=0, le=100)
    rainfall_mm: float | None = Field(default=None, ge=0, allow_inf_nan=False)


TopStoriesAdapter = TypeAdapter(list[int])


class HackerNewsItem(BaseModel):
    id: int
    type: Literal["story", "job", "comment", "poll", "pollopt"]
    title: str | None = None
    url: str | None = None
    deleted: bool = False
    dead: bool = False

    @property
    def is_active_story(self) -> bool:
        return (
            self.type == "story"
            and not self.deleted
            and not self.dead
            and bool(self.title and self.title.strip())
        )


class CachedRate(BaseModel):
    rate: float = Field(gt=0, allow_inf_nan=False, strict=True)


class ExchangeRate(CachedRate):
    date: date
    base: Literal["USD"]
    quote: Literal["INR"]


RatesAdapter = TypeAdapter(list[ExchangeRate])


async def main() -> None:
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
        (
            (weather_brief, weather_cached_at),
            (stories, stories_cached_at),
            (exchange_rate, rate_cached_at),
        ) = await asyncio.gather(
            get_weather(client), get_top_stories(client), get_exchange_rate(client)
        )

    if weather_brief:
        rainfall = (
            f"{weather_brief.rainfall_mm:g} mm"
            if weather_brief.rainfall_mm is not None
            else "unavailable"
        )
        print(
            f"\nPotheri: {weather_brief.temp_mean}°C"
            f" | Rain chance: {weather_brief.rain_chance:g}%"
            f" | Expected rainfall: {rainfall}"
        )
        if weather_cached_at:
            print(f"  (Cached from {weather_cached_at})")
    else:
        print("\nWeather data is currently unavailable.")

    print("\n----Today's Top Stories----")

    if stories:
        for index, story in enumerate(stories, 1):
            url = story.url or "No external URL"
            print(f"\nStory {index}: {story.title}\n   Url: {url}")
        if stories_cached_at:
            print(f"\n  (Cached from {stories_cached_at})")
    else:
        print("\nTop stories are currently unavailable.")

    if exchange_rate is not None:
        print(f"\nToday's exchange rate: 1 USD = {exchange_rate} INR")
        if rate_cached_at:
            print(f"  (Cached from {rate_cached_at})")
    else:
        print("\nExchange data is currently unavailable.")


def save_cache(source: str, payload: dict | list) -> None:
    cache: dict = {}
    if CACHE_FILE.exists():
        try:
            loaded = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cache = loaded
        except (ValueError, OSError) as err:
            logger.warning("Error while loading existing cache: %s", err)

    cache[source] = {"cached_at": time.time(), "payload": payload}

    tmp_file = CACHE_FILE.with_suffix(".tmp")
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        os.replace(tmp_file, CACHE_FILE)
    except OSError as err:
        logger.error("Failed to write cache for %s: %s", source, err)


def load_cache(source: str) -> tuple[dict | list, str] | None:
    if not CACHE_FILE.exists():
        return None

    try:
        loaded = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return None

        entry = loaded.get(source)
        if not isinstance(entry, dict):
            return None

        payload = entry.get("payload")
        cached_at = entry.get("cached_at")
        if payload is None or not isinstance(cached_at, (int, float)):
            return None

        readable_time = datetime.fromtimestamp(cached_at).strftime("%Y-%m-%d %H:%M:%S")
        return payload, readable_time
    except (OSError, ValueError, OverflowError) as err:
        logger.warning("Error while reading cache for %s: %s", source, err)
        return None


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    params: dict | None = None,
    maximum_attempts: int = 3,
) -> httpx.Response:
    for attempt in range(maximum_attempts):
        is_last_attempt = attempt == maximum_attempts - 1
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as err:
            status = err.response.status_code
            if status not in RETRYABLE_STATUS_CODES or is_last_attempt:
                raise

            retry_after = err.response.headers.get("Retry-After")
            delay = back_off_time(attempt, retry_after)
            if delay > MAX_RETRY_AFTER:
                logger.error(
                    "Server requested too long of a wait (%.1fs > %.1fs); aborting",
                    delay,
                    MAX_RETRY_AFTER,
                )
                raise

            logger.warning(
                "HTTP %s in attempt %d/%d; retrying after %.2fs",
                status,
                attempt + 1,
                maximum_attempts,
                delay,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as err:
            if is_last_attempt:
                raise

            delay = back_off_time(attempt)
            logger.warning(
                "%s in attempt %d/%d; retrying after %.2fs",
                type(err).__name__,
                attempt + 1,
                maximum_attempts,
                delay,
            )

        await asyncio.sleep(delay)

    raise RuntimeError("fetch exited loop unexpectedly")


def back_off_time(attempt: int, retry_after: str | None = None) -> float:
    if retry_after is not None:
        cleaned = retry_after.strip()
        if cleaned.isdigit():
            delay = float(cleaned)
            return (
                min(MAX_RETRY_AFTER, delay + uniform(0, 1.0))
                if delay <= MAX_RETRY_AFTER
                else delay
            )

        try:
            retry_dt = parsedate_to_datetime(cleaned)
            if retry_dt.tzinfo is None:
                retry_dt = retry_dt.replace(tzinfo=UTC)

            delay = max(0.0, (retry_dt - datetime.now(UTC)).total_seconds())
            return (
                min(MAX_RETRY_AFTER, delay + uniform(0, 1.0))
                if delay <= MAX_RETRY_AFTER
                else delay
            )
        except TypeError, ValueError:
            pass

    safe_attempt = max(0, attempt)
    ceiling = min(MAX_BACKOFF, BASE_DELAY * (2**safe_attempt))
    return uniform(0, ceiling)


async def get_weather(client: httpx.AsyncClient) -> tuple[Weather | None, str | None]:
    params = {
        "latitude": 12.82,
        "longitude": 80.04,
        "daily": "temperature_2m_mean,precipitation_probability_max,rain_sum,showers_sum",
        "forecast_days": 1,
        "timezone": "auto",
    }
    try:
        logger.info("Fetching weather forecast from Open-Meteo")
        weather_response = await fetch(
            client=client,
            url="https://api.open-meteo.com/v1/forecast",
            params=params,
        )
        weather_data = OpenMeteoResponse.model_validate_json(weather_response.content)
        daily = weather_data.daily
        result = Weather(
            temp_mean=daily.temp_mean[0],
            rain_chance=daily.rain_chance[0],
            rainfall_mm=daily.rain_sum[0] + daily.showers_sum[0],
        )
        save_cache("weather", result.model_dump())
        logger.info("Weather forecast fetched and cached successfully")
        return result, None

    except httpx.HTTPError as err:
        logger.error("Weather request failed: %s", err)
    except ValidationError as err:
        logger.error("Weather data validation failed: %s", err)

    cached = load_cache("weather")
    if cached:
        payload, cached_at = cached
        try:
            logger.info("Using cached weather data from %s", cached_at)
            return Weather.model_validate(payload), cached_at
        except ValidationError as err:
            logger.warning("Cached weather data is invalid: %s", err)

    return None, None


async def get_story(client: httpx.AsyncClient, item_id: int) -> HackerNewsItem | None:
    url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
    try:
        response = await fetch(client, url)
        item = HackerNewsItem.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as err:
        logger.info("Skipping item %d due to: %s", item_id, err)
        return None

    if item.is_active_story:
        return item
    return None


async def get_top_stories(
    client: httpx.AsyncClient,
) -> tuple[list[HackerNewsItem] | None, str | None]:
    stories: list[HackerNewsItem] = []
    try:
        logger.info("Fetching top 5 stories from Hacker News")
        ids_response = await fetch(
            client, "https://hacker-news.firebaseio.com/v0/topstories.json"
        )
        ids = TopStoriesAdapter.validate_json(ids_response.content)[:50]

        # gather preserves ranking even when items finish out of order.
        for start in range(0, len(ids), 5):
            batch = ids[start : start + 5]
            items = await asyncio.gather(*(get_story(client, i) for i in batch))
            stories.extend(item for item in items if item is not None)
            if len(stories) >= 5:
                stories = stories[:5]
                break

        if stories:
            save_cache("top_stories", [story.model_dump() for story in stories])
            logger.info("Top stories fetched and cached successfully")
            return stories, None

        logger.warning(
            "No valid stories retrieved from live API; falling back to cache"
        )

    except httpx.HTTPError as err:
        logger.error("Hacker News request failed: %s", err)
    except ValidationError as err:
        logger.error("Hacker News top stories validation failed: %s", err)

    cached = load_cache("top_stories")
    if cached:
        payload, cached_at = cached
        if isinstance(payload, list):
            try:
                cached_stories = [
                    HackerNewsItem.model_validate(item) for item in payload
                ]
                cached_stories = [s for s in cached_stories if s.is_active_story][:5]
                if cached_stories:
                    logger.info("Using cached top stories from %s", cached_at)
                    return cached_stories, cached_at
            except ValidationError as err:
                logger.warning("Cached top stories data is invalid: %s", err)

    return None, None


async def get_exchange_rate(
    client: httpx.AsyncClient,
) -> tuple[float | None, str | None]:
    frankfurter_url = "https://api.frankfurter.dev/v2/rates"
    params = {"base": "USD", "quotes": "INR"}

    try:
        logger.info("Fetching exchange rate from Frankfurter")
        exchange_response = await fetch(
            client=client, url=frankfurter_url, params=params
        )
        exchange_rate_details = RatesAdapter.validate_json(exchange_response.content)
        if exchange_rate_details:
            rate = exchange_rate_details[0].rate
            save_cache("exchange_rate", {"rate": rate})
            logger.info("Exchange rate fetched and cached successfully")
            return rate, None

        logger.warning("Exchange API returned empty rates; falling back to cache")

    except httpx.HTTPError as err:
        logger.error("Exchange API request failed: %s", err)
    except ValidationError as err:
        logger.error("Exchange rate validation failed: %s", err)

    cached = load_cache("exchange_rate")
    if cached:
        payload, cached_at = cached
        try:
            rate = CachedRate.model_validate(payload).rate
            logger.info("Using cached exchange rate from %s", cached_at)
            return rate, cached_at
        except ValidationError as err:
            logger.warning("Cached exchange rate is invalid: %s", err)

    return None, None


def cli() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    cli()
