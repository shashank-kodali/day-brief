# `day_brief` — Resilient CLI Daily Briefing

A lightweight Python CLI utility that aggregates a daily weather forecast, top Hacker News stories, and the live USD-to-INR exchange rate. Built with strict runtime schema validation, AWS-style exponential backoff with full jitter, structured file logging, and atomic stale-if-error JSON caching.

---

## Features

* **Multi-Source Aggregation:**
  * **Weather:** Mean temperature, maximum hourly precipitation probability, and expected daily rainfall in millimetres (rain plus showers) via the [Open-Meteo API](https://open-meteo.com/).
  * **Tech News:** Top 5 active stories (filtering out dead, deleted, and non-story items) via the [Hacker News Firebase API](https://github.com/HackerNews/API) using persistent `requests.Session` connection pooling.
  * **Currency:** Live USD → INR exchange rate via the [Frankfurter API](https://frankfurter.dev/).
* **Resilient HTTP Retries:**
  * Retries transient failures (`408`, `429`, `500`, `502`, `503`, `504`, `Timeout`, and `ConnectionError`).
  * Respects `Retry-After` headers (both integer seconds and HTTP-date formats) up to a configurable `60s` safety cap.
  * Implements **AWS Full Jitter** (`uniform(0, min(MAX_BACKOFF, BASE_DELAY * 2^attempt))`) to prevent thundering-herd retry spikes.
* **Strict Schema Validation:** Validates all incoming API responses and cached payloads at runtime using **Pydantic v2** (`BaseModel` and `TypeAdapter`).
* **Atomic Stale-If-Error Caching:**
  * Automatically caches successful responses in `.cache/brief_cache.json` using temporary file writes and `os.replace()` to prevent partial/corrupted files.
  * Falls back seamlessly to cached data—displaying the exact timestamp of the cached snapshot—whenever an upstream API is unreachable or returns invalid data.
* **Structured File Logging:** Logs operational telemetry, retry attempts, and validation errors to `day_brief.log`.

---

## Project Structure

```text
day_brief/
├── .cache/
│   └── brief_cache.json      # Auto-generated JSON cache (git-ignored)
├── src/
│   └── day_brief/
│       └── main.py           # Core CLI application, retry engine, and cache layer
├── day_brief.log             # Structured runtime logs (git-ignored)
├── pyproject.toml            # Project metadata and dependencies
└── README.md