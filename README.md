# Tomato Live

Order dispatch and live tracking backend (Python, FastAPI, PostgreSQL, Redis).

Live: https://tomato-live-harisha.onrender.com  
API docs: https://tomato-live-harisha.onrender.com/docs

## Setup
1. `pip install -r requirements.txt`
2. Set the variables listed in `.env.example` in your environment.
3. `uvicorn main:app --reload`

## Test logins
| Role | Email | Password |
|---|---|---|
| Customer | cust1@example.com | test12345 |
| Restaurant | rest1@example.com | test12345 |
| Rider | rider1@example.com | test12345 |

Admin: `admin@tomato.live`, password set by `ADMIN_PASSWORD`.

## Live tracking
`GET /api/orders/{id}/track` with a Bearer token. It is an SSE stream that sends status, rider position and ETA every 2 seconds.

## Tests
- `python test_dispatch.py`: 20 parallel accepts, only one wins
- `python simulator.py`: 200 orders, 100 riders, checks double assignment and capacity

## Feature status
| Feature | Status |
|---|---|
| Auth and roles, order states, idempotency | Built |
| Rider locations, dispatch, SSE tracking, ETA | Built |
| Signed payment webhook | Built |
| AI support and delay reasons | Built |
| Order batching, surge pricing, rate limiting | Not built |

## AI usage log
| Date | Tool | Used for |
|---|---|---|
| 22 to 27 Dec 2026 | Claude | Plan, code generation, debugging, tests and documentation |
