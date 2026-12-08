# API Time Machine

**Live API docs:** https://api-time-machine-mt2a.onrender.com/docs (calls need an API token)

_Free hosting: the first request after a quiet spell can take about a minute, and demo data resets on restart (the live copy uses SQLite)._

**Record real API traffic. Replay it on your new version. Find out what will break before you deploy.**

Unit tests check what you *thought* of. Real traffic contains what clients *actually* send.
API Time Machine records real request/response pairs from the running version, replays them against
the new version, and reports every difference, classified as **breaking**, **suspicious** or **safe**.
An optional LLM (Gemini, free tier) turns the diff into a plain-language report with a fix per breaking change.

```
$ python -m demo.run_demo
Replay 1: 200 requests | 194 breaking | 0 suspicious | 0 safe   <- request-level verdict (worst change wins)

## BREAKING (7)
- GET /cart: status code 200 -> 410 (seen in 29 requests)
- GET /products: `$.total` changed type number -> string (seen in 45 requests)
- GET /products/{id}: field `$.in_stock` was removed (seen in 92 requests)
- GET /products/{id}: `$.price` changed type number -> string (seen in 92 requests)
- POST /orders: field `$.order_id` was removed (seen in 28 requests)
  ...
## SUSPICIOUS (2)
- GET /products: value of `$.discount` changed (e.g. 10 -> 15) (seen in 21 requests)
- GET /products/{id}: slower: median 0.8 ms -> 152.6 ms (seen in 92 requests)
## SAFE (5)
- GET /products/{id}: new field `$.rating` (number) (seen in 92 requests)
  ...
```

## Architecture

```mermaid
flowchart LR
    C[Clients] --> V1[Your API v1<br/>+ RecorderMiddleware]
    V1 -- copy of req/resp<br/>(secrets masked, async) --> TM[Time Machine API<br/>FastAPI]
    TM --> DB[(Postgres<br/>recordings, replays, results)]
    CI[CI / CLI] -- POST /replays --> TM
    TM -- enqueue --> R[(Redis)] --> W[Celery worker]
    W -- replay recorded requests<br/>async, concurrency 8 --> V2[Your API v2]
    W --> D[Diff engine<br/>rules decide severity]
    D --> E[Explainer<br/>Gemini or rule-based]
    E --> DB
    TM --> REP[JSON results + HTML report]
```

| Part | File | What it does |
|---|---|---|
| Recorder | `timemachine/recorder.py` | ASGI middleware. Copies each request/response, ships it in the background. If the collector is down the app is unaffected. Sampling + path excludes. |
| Masking | `timemachine/masking.py` | `Authorization`, cookies, `password`, `token`... replaced with `***` **before** storing. |
| Collector API | `timemachine/main.py` | `/ingest`, `/ingest/batch`, `/sessions`, `/replays`, `/replays/{id}/results`, `/replays/{id}/report.html` |
| Replayer | `timemachine/replay.py` | Async `httpx` with a semaphore. Drops masked headers, adds `extra_headers` (e.g. a staging token). |
| Diff engine | `timemachine/diffing.py` | Recursive JSON diff with JSONPath-like paths (`$.items[3].price`) and ignore rules (`$.created_at`, `$.items[*].id`). |
| Explainer | `timemachine/explainer.py` | Groups changes per endpoint (`/products/42` -> `/products/{id}`). Gemini writes the report; on no key/any error, rule-based text. |
| CLI | `timemachine/cli.py` | For CI: start replay, wait, print summary, **exit 1 on breaking changes**. |

### Severity rules (the LLM never decides these)

| Change | Severity | Why |
|---|---|---|
| Field removed, type changed, 2xx -> non-2xx, request failed, JSON -> non-JSON | breaking | Existing clients crash or mis-parse |
| Value changed, list length changed, other status change, latency regression (> 2x **and** > +50 ms) | suspicious | Might be intended; a human should look |
| New field | safe | Well-behaved clients ignore unknown fields |

## Quick start

### Option A: no Docker (SQLite, Celery in eager mode)
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q                 # 25 tests
python -m demo.run_demo             # starts collector + shop v1 + shop v2, records 200 requests, replays
```

### Option B: full stack with Docker
```bash
cp .env.example .env                # set a token; optionally GEMINI_API_KEY
docker compose up --build
python -m demo.traffic http://localhost:8001 200     # traffic to v1 (recorded)
python -m timemachine.cli --server http://localhost:9000 --token <token> \
    --session demo --target http://shop-v2:8002 --ignore '$.created_at'
# open http://localhost:9000/replays/1/report.html?token=<token>
```
Swagger docs: http://localhost:9000/docs

### Using it on your own API
```python
from timemachine.recorder import RecorderMiddleware
app.add_middleware(RecorderMiddleware, collector_url="http://localhost:9000",
                   token="...", session="staging-2026-12-08", sample_rate=0.1)
```
Then in CI, after deploying the new version to a staging URL:
```bash
python -m timemachine.cli --server $TM_URL --token $TM_TOKEN --session staging-2026-12-08 \
  --target $STAGING_URL --ignore '$.created_at' --header "Authorization: Bearer $STAGING_TOKEN"
```

### Gemini (optional, free tier)
Get a key at https://aistudio.google.com/apikey, put it in `.env` as `GEMINI_API_KEY`.
Default model `gemini-3.8-flash` (listed as free-tier on Google's pricing page, checked 7 Dec 2026; change `GEMINI_MODEL` if that changes).
Only grouped change descriptions are sent to Gemini, never raw request/response bodies.

## Measured results (demo)

Measured on 7 Dec 2026 in a 4-core Linux container, SQLite, Celery eager mode, Python 3.13.
Nothing below is an estimate.

| What | Result |
|---|---|
| Planted changes in demo v2 detected | 5/5 breaking, 2/2 suspicious, 2/2 safe (see `demo/shop.py` header for the list) |
| False alarms from the `created_at` timestamp | 0 with `--ignore '$.created_at'` |
| Recording overhead | Not measured yet (TODO: k6 run with and without middleware) |
| Replay of 1,000 recorded requests | 8.7 s end to end (includes diff + summary). Note: demo v2 adds a deliberate 150 ms delay on ~45% of requests, so this mostly measures that delay at concurrency 8 |

## Honest limitations

- **Side effects:** replaying `POST /orders` creates real orders on the target. Replay only against staging/test environments, never production.
- **Auth:** real tokens are masked on purpose, so replays need `extra_headers` (a staging token).
- **Stateful data:** if v1 and v2 run on different data, values will differ. Use `ignore_paths` or replay against a DB snapshot.
- **List diff is by index.** Reordered lists show as value changes. Matching list items by key (`id`) is a TODO.
- **Non-JSON bodies** are compared as plain text, and non-JSON request bodies are not masked.
- **Recorder** keeps up to 256 KB per body and does not support streaming responses well.
- **Docker setup** was written but not run in the build environment (no Docker daemon there). What was run: all tests, the no-Docker demo, and the same flow with a real Redis broker + a separate Celery worker process (SQLite instead of Postgres).
- Single shared token for auth. Fine for a team tool, not multi-tenant.

## Roadmap
- Match list items by key; OpenAPI-aware diff (know which fields are optional)
- GitHub Action that posts the summary as a PR comment
- Measure recorder overhead with k6
- HAR file import (record from browser DevTools)

## Tech
Python 3.11+, FastAPI, SQLAlchemy 2, Postgres, Redis, Celery, httpx (async), pytest + respx, Docker Compose, GitHub Actions, Gemini API (optional).
