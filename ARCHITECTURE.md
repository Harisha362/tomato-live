# Architecture

```mermaid
flowchart LR
  C[Customer, restaurant, rider] --> API[FastAPI]
  P[Payment provider] -->|signed webhook| API
  API --> DB[(PostgreSQL)]
  API -->|locations, queue| R[(Redis)]
  W[4 dispatch worker threads] --> R
  W --> DB
  API -->|SSE| C
  API --> AI[Groq LLM]
```

## Data model
- users: role, password hash, capacity, location
- orders: customer, restaurant, rider, total, status, paid, idempotency key
- offers: order, rider, status, expiry
- order_events: status history
- payment_events: processed event ids
- Redis: `riders` (GEO), `riders:seen` (last ping), `dispatch` (delayed queue)

## Double assignment
- One open offer per order (unique index).
- Accept runs in one transaction and locks the rider row, so capacity cannot be exceeded.
- The order is updated only where `rider_id IS NULL`.
- An accept after 30 seconds fails the expiry check and returns 409.

## Location scaling
Each ping is two in-memory Redis writes and no database write. Riders silent for 60 seconds are ignored.

## Trade-offs
- API and workers share one process: simple to deploy, but they cannot scale separately.
- ETA uses straight-line distance at about 20 km per hour, not roads.
- Delay reasons come from fixed rules; the AI only words the answer.
- A free Redis instance may lose the queue on restart; waiting READY orders are re-queued at startup.
- The webhook secret falls back to the public test value from the brief.
