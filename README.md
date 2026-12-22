# Tomato Live

Backend for food order dispatch and live rider tracking, built with Python and FastAPI.

## Feature status

| Feature | Status |
|---|---|
| Server setup, `/health`, `/docs` | In progress |
| M1 Login and roles | Not started |
| M2 Order states, no duplicate orders | Not started |
| M3 Rider locations | Not started |
| M4 Dispatch | Not started |
| M5 Live tracking and ETA | Not started |
| M6 Payment webhook | Not started |
| M7 AI support | Not started |
| Test hooks (`/api/eval/actors`, rider offers) | Not started |
| G1 Race tests, G2 Simulator | Not started |

## Tech stack

- Python and FastAPI (server)
- PostgreSQL (permanent data, planned)
- Redis (rider locations and job queue, planned)

## Setup (Windows, Command Prompt)

You need Python and Git installed.

```
git clone https://github.com/Harisha362/tomato-live.git
cd tomato-live
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then open:

- Health check: http://127.0.0.1:8000/health
- API docs: http://127.0.0.1:8000/docs

## Environment variables

None yet. They will be listed in `.env.example` when added. Real secrets go in `.env`, which is never uploaded.

## Live link

Not deployed yet.

## Test logins

Not available yet. They will be added with the login feature.

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 22 Dec 2026 | Claude | Project plan, setup steps, first server code, README draft |
