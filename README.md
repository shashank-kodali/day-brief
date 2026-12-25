# day_brief

Get the daily forecast for Potheri, up to five top Hacker News stories, and the latest USD-to-INR exchange rate in one terminal command.

## Quick start

The project requires Python 3.14 or newer and uses [uv](https://docs.astral.sh/uv/) to manage dependencies. Run these commands from the repository root. No API keys are required.

```bash
uv sync --locked
uv run day_brief
```

You can also run the same CLI with `uv run python -m day_brief.main`.

### Example output (abridged)

```text
Potheri: 24.8°C | Rain chance: 2% | Expected rainfall: 0.1 mm

----Today's Top Stories----

Story 1: Open-source AI backers are organizing for a Washington fight
   Url: https://www.semafor.com/article/12/23/2026/open-source-ai-backers-are-organizing-for-a-washington-fight

...

Today's exchange rate: 1 USD = 92.75 INR
```

## How the briefing works

The [CLI entry point](pyproject.toml) calls `cli()` in [main.py](src/day_brief/main.py). It starts the event loop with `asyncio.run(main())`. The three sources share one `httpx.AsyncClient` and run concurrently through `asyncio.gather()`. The CLI prints the results in the same order every time.

| Source | What the CLI shows |
| --- | --- |
| [Open-Meteo](https://open-meteo.com/) | Mean temperature, maximum precipitation probability, and total rain plus showers for Potheri (12.82° N, 80.04° E). |
| [Hacker News](https://github.com/HackerNews/API) | Up to five active stories in rank order. Stories without a link show `No external URL`. |
| [Frankfurter](https://frankfurter.dev/) | The latest available rate for 1 USD in INR. |

Hacker News requires a second round of requests. After fetching the ranked IDs, the CLI checks up to 50 items in batches of five. It skips failed requests, non-story items, dead or deleted stories, and blank titles. It stops once it has five valid stories or runs out of candidates.

The location and currency pair are set in `main.py`. The CLI has no configuration flags.

## Retries and cached results

Each run requests fresh data. Pydantic validates API responses and cached data for each source independently. If one source fails or returns no usable data, the other sections can still display fresh results.

- **Timeouts and retries.** HTTPX uses a 10-second timeout and follows redirects. Each request gets up to three attempts for network errors, timeouts, or HTTP status codes `408`, `429`, `500`, `502`, `503`, and `504`.
- **Retry delays.** The CLI accepts `Retry-After` in seconds or as an HTTP date. It stops retrying if the server asks it to wait more than 60 seconds. Without a usable header, it uses exponential backoff with full jitter. Only the affected task pauses.
- **Cache.** Successful results update `.cache/brief_cache.json` through a temporary file and an atomic replacement. A fallback section shows the local time it was saved, such as `(Cached from 2026-12-25 09:15:00)`. Cached entries have no expiry, so check the timestamp. If no valid entry exists, that section reports that it is unavailable.
- **Logs.** Check `day_brief.log` in the repository root for request status, retries, validation failures, and cache activity.

## Runtime with and without asyncio

Using asyncio reduced the median time to print a complete briefing from **4.31 seconds to 1.87 seconds** in this benchmark. That saved 2.44 seconds per briefing, a 57% reduction.

| Implementation | Median runtime | Fastest to slowest |
| --- | ---: | ---: |
| Without asyncio, sequential `httpx.Client` | 4.31 s | 4.13–6.65 s |
| With asyncio, concurrent `httpx.AsyncClient` | 1.87 s | 1.65–2.47 s |

On December 25, 2026, we ran six pairs of tests, alternating which version ran first. The sequential version was a temporary copy of `main.py` that used synchronous HTTPX calls for every request. Each run started a fresh Python process with an empty cache and completed eight live HTTP requests without retries. Timings include startup, validation, cache writes, and output. Network conditions and API response times can change the results.

## Development

[main.py](src/day_brief/main.py) contains the CLI, data models, HTTP requests, retries, and cache handling. [pyproject.toml](pyproject.toml) defines the dependencies and console command. [uv.lock](uv.lock) pins the resolved dependencies.

Run the lint and formatting checks from the repository root.

```bash
uv run ruff check src
uv run ruff format --check src
```
