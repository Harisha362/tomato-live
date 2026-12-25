import os
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt
import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPBearer
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

# ---------- database ----------
from psycopg_pool import ConnectionPool

pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=2, max_size=10,
                      kwargs={"row_factory": dict_row, "prepare_threshold": None},
                      check=ConnectionPool.check_connection, open=True)

from psycopg_pool import ConnectionPool

pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=2, max_size=10,
                      kwargs={"row_factory": dict_row, "prepare_threshold": None},
                      check=ConnectionPool.check_connection, open=True)

def query(sql, params=()):
    with pool.connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone() if cur.description else None

# ---------- what the user must send ----------
class Login(BaseModel):
    email: str = Field(min_length=5)
    password: str = Field(min_length=8, max_length=64)

class Register(Login):
    role: Literal["customer", "restaurant", "rider"]

# ---------- token (digital ID card) ----------
def make_token(user):
    data = {"sub": str(user["id"]), "role": user["role"],
            "exp": datetime.now(timezone.utc) + timedelta(days=1)}
    return jwt.encode(data, os.environ["JWT_SECRET"], algorithm="HS256")

def current_user(cred=Depends(bearer)):
    try:
        return jwt.decode(cred.credentials, os.environ["JWT_SECRET"], algorithms=["HS256"])
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Token invalid or expired")

# ---------- addresses ----------
@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/api/auth/register", status_code=201)
def register(body: Register):
    hashed = bcrypt.hashpw(body.password.encode()[:72], bcrypt.gensalt()).decode()
    user = query("""INSERT INTO users (email, password_hash, role) VALUES (%s, %s, %s)
                    ON CONFLICT (email) DO NOTHING RETURNING id, role""",
                 (body.email, hashed, body.role))
    if user is None:
        raise HTTPException(409, "Email already registered")
    return {"token": make_token(user)}

@app.post("/api/auth/login")
def login(body: Login):
    user = query("SELECT * FROM users WHERE email = %s", (body.email,))
    if not user or not bcrypt.checkpw(body.password.encode()[:72], user["password_hash"].encode()):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(user)}

@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return {"id": user["sub"], "role": user["role"]}
    # ========== ORDERS ==========
from fastapi import Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteError

query("""CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    customer_id INT NOT NULL,
    restaurant_id INT NOT NULL,
    rider_id INT,
    total INT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLACED',
    idem_key TEXT NOT NULL,
    UNIQUE (customer_id, idem_key))""")

# every error looks the same
@app.exception_handler(StarletteError)
def http_error(request, exc):
    return JSONResponse({"error": {"code": exc.status_code, "message": exc.detail}}, exc.status_code)

@app.exception_handler(RequestValidationError)
def input_error(request, exc):
    first = exc.errors()[0]
    return JSONResponse({"error": {"code": 422, "message": f"{first['loc'][-1]}: {first['msg']}"}}, 422)

# (from status, to status): who is allowed
ALLOWED = {
    ("PLACED", "ACCEPTED"): ["restaurant"],
    ("ACCEPTED", "READY"): ["restaurant"],
    ("READY", "PICKED_UP"): ["rider"],
    ("PICKED_UP", "DELIVERED"): ["rider"],
    ("PLACED", "CANCELLED"): ["customer", "restaurant"],
    ("ACCEPTED", "CANCELLED"): ["restaurant"],
}

class NewOrder(BaseModel):
    restaurant_id: int
    total: int = Field(gt=0, le=100000)

class NewStatus(BaseModel):
    status: str

def find_order(order_id, user):
    order = query("SELECT * FROM orders WHERE id = %s", (order_id,))
    # people can only see their own orders
    if not order or (user["role"] != "admin" and str(order[user["role"] + "_id"]) != user["sub"]):
        raise HTTPException(404, "Order not found")
    return order

@app.post("/api/orders", status_code=201)
def create_order(body: NewOrder, idempotency_key: str = Header(min_length=1, max_length=100),
                 user=Depends(current_user)):
    if user["role"] != "customer":
        raise HTTPException(403, "Only customers can order")
    if not query("SELECT id FROM users WHERE id = %s AND role = 'restaurant'", (body.restaurant_id,)):
        raise HTTPException(404, "Restaurant not found")
    query("""INSERT INTO orders (customer_id, restaurant_id, total, idem_key)
             VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id""",
          (user["sub"], body.restaurant_id, body.total, idempotency_key))
    # same key again returns the same order
    return query("SELECT * FROM orders WHERE customer_id = %s AND idem_key = %s",
                 (user["sub"], idempotency_key))

@app.get("/api/orders/{order_id}")
def get_order(order_id: int, user=Depends(current_user)):
    return find_order(order_id, user)

@app.post("/api/orders/{order_id}/status")
def change_status(order_id: int, body: NewStatus, user=Depends(current_user)):
    order = find_order(order_id, user)
    who = ALLOWED.get((order["status"], body.status))
    if who is None:
        raise HTTPException(409, f"Cannot go from {order['status']} to {body.status}")
    if user["role"] not in who + ["admin"]:
        raise HTTPException(403, "Your role cannot do this")
    if body.status == "ACCEPTED" and not order["paid"]:
        raise HTTPException(409, "Order is not paid yet")
    # update only if nobody changed the status in the meantime
    updated = query("UPDATE orders SET status = %s WHERE id = %s AND status = %s RETURNING *",
                    (body.status, order_id, order["status"]))
    if not updated:
        raise HTTPException(409, "Order was just changed, try again")
    if body.status == "READY":
        r.zadd("dispatch", {str(order_id): time.time()})   # put in the queue
    return updated
   
    # ========== PAYMENTS ==========
import hashlib, hmac, json, time
from fastapi import Request

query("ALTER TABLE orders ADD COLUMN IF NOT EXISTS paid BOOLEAN NOT NULL DEFAULT FALSE")
query("CREATE TABLE IF NOT EXISTS payment_events (id TEXT PRIMARY KEY)")

@app.post("/api/payments/webhook")
async def payment_webhook(request: Request):
    raw = await request.body()
    # test value from the task, used only if Render does not provide one
    secret = os.environ.get("PAYMENT_WEBHOOK_SECRET") or "whsec_aiopen_r2_test"
    try:
        parts = dict(p.split("=", 1) for p in request.headers["X-Signature"].split(","))
        sent_at = int(parts["t"])
        expected = hmac.new(secret.encode(), f"{sent_at}.".encode() + raw,
                            hashlib.sha256).hexdigest()
        genuine = hmac.compare_digest(expected.encode(), parts["v1"].encode())
    except (KeyError, ValueError):
        genuine = False
    # reject fake messages and ones older than 5 minutes
    if not genuine or abs(time.time() - sent_at) > 300:
        raise HTTPException(401, "Invalid signature")
    try:
        event = json.loads(raw)
        event_id, kind = str(event["id"]), event["type"]
        order_id, amount = int(event["data"]["order_id"]), event["data"]["amount"]
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, "Bad event")
    if kind != "payment.succeeded":
        raise HTTPException(400, "Unknown event type")
    if not query("SELECT id FROM orders WHERE id = %s AND total = %s", (order_id, amount)):
        raise HTTPException(400, "Order or amount does not match")
    # remember the event and mark paid in one step, so a repeat does nothing
    first_time = query("""WITH ev AS (INSERT INTO payment_events (id) VALUES (%s)
                              ON CONFLICT DO NOTHING RETURNING id)
                          UPDATE orders SET paid = TRUE
                          WHERE id = %s AND EXISTS (SELECT 1 FROM ev) RETURNING id""",
                       (event_id, order_id))
    return {"ok": True, "duplicate": first_time is None}
    # ========== RIDERS AND TEST HOOK ==========
import uuid
import redis

r = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

query("""ALTER TABLE users ADD COLUMN IF NOT EXISTS capacity INT DEFAULT 2,
         ADD COLUMN IF NOT EXISTS lat FLOAT, ADD COLUMN IF NOT EXISTS lng FLOAT""")

class Point(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lng: float = Field(ge=-180, le=180)

class Actors(BaseModel):
    riders: int = Field(0, ge=0, le=500)
    restaurants: int = Field(0, ge=0, le=500)
    customers: int = Field(0, ge=0, le=500)
    near: Point
    rider_capacity: int = Field(2, ge=1, le=10)

def save_location(rider_id, lat, lng):
    r.geoadd("riders", (lng, lat, str(rider_id)))      # where the rider is
    r.zadd("riders:seen", {str(rider_id): time.time()})  # when we last heard

def is_online(rider_id):
    seen = r.zscore("riders:seen", str(rider_id))
    return seen is not None and time.time() - seen < 60

def nearest_riders(lat, lng, km=5):   # dispatch will use this
    ids = r.geosearch("riders", longitude=lng, latitude=lat, radius=km, unit="km", sort="ASC")
    return [int(i) for i in ids if is_online(i)]

@app.post("/api/eval/actors")
def create_actors(body: Actors):
    if os.environ.get("ENABLE_EVAL") != "true":
        raise HTTPException(404, "Not found")
    hashed = bcrypt.hashpw(uuid.uuid4().hex.encode(), bcrypt.gensalt()).decode()
    result = {}
    for role in ["rider", "restaurant", "customer"]:
        row = query("""WITH new AS (
              INSERT INTO users (email, password_hash, role, capacity, lat, lng)
              SELECT gen_random_uuid()::text || '@eval.test', %s, %s, %s, %s, %s
              FROM generate_series(1, %s) RETURNING id)
            SELECT array_agg(id) AS ids FROM new""",
            (hashed, role, body.rider_capacity, body.near.lat, body.near.lng,
             getattr(body, role + "s")))
        people = []
        for i in row["ids"] or []:
            person = {"id": i, "token": make_token({"id": i, "role": role})}
            if role == "rider":
                person["capacity"] = body.rider_capacity
                save_location(i, body.near.lat, body.near.lng)
            people.append(person)
        result[role + "s"] = people
    return result

@app.post("/api/riders/{rider_id}/location")
def update_location(rider_id: int, body: Point, user=Depends(current_user)):
    if user["role"] != "rider" or user["sub"] != str(rider_id):
        raise HTTPException(403, "Riders can only update their own location")
    save_location(rider_id, body.lat, body.lng)
    return {"ok": True}
    # ========== DISPATCH ==========
import threading

query("""CREATE TABLE IF NOT EXISTS offers (
    id SERIAL PRIMARY KEY, order_id INT NOT NULL, rider_id INT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN', expires_at TIMESTAMPTZ NOT NULL)""")
query("CREATE UNIQUE INDEX IF NOT EXISTS one_open_offer ON offers (order_id) WHERE status = 'OPEN'")

def later(order_id, seconds):
    r.zadd("dispatch", {str(order_id): time.time() + seconds})

def dispatch(order_id):
    query("UPDATE offers SET status='EXPIRED' WHERE order_id=%s AND status='OPEN' AND expires_at<=now()", (order_id,))
    order = query("""SELECT o.status, o.rider_id, u.lat, u.lng FROM orders o
                     JOIN users u ON u.id = o.restaurant_id WHERE o.id=%s""", (order_id,))
    if not order or order["status"] != "READY" or order["rider_id"] or order["lat"] is None:
        return
    if query("SELECT id FROM offers WHERE order_id=%s AND status='OPEN'", (order_id,)):
        return later(order_id, 2)
    online = set(r.zrangebyscore("riders:seen", time.time() - 60, "+inf"))
    near = r.geosearch("riders", longitude=order["lng"], latitude=order["lat"],
                       radius=5, unit="km", sort="ASC")
    ids = [int(i) for i in near if i in online]
    # nearest rider who has space and was not just offered this order
    rider = query("""SELECT u.id FROM unnest(%s::int[]) WITH ORDINALITY AS c(id, pos)
        JOIN users u ON u.id = c.id
        WHERE NOT EXISTS (SELECT 1 FROM offers f WHERE f.order_id=%s AND f.rider_id=u.id
                          AND f.expires_at > now() - interval '5 minutes')
          AND u.capacity >
              (SELECT count(*) FROM orders WHERE rider_id=u.id AND status IN ('READY','PICKED_UP'))
            + (SELECT count(*) FROM offers WHERE rider_id=u.id AND status='OPEN' AND expires_at>now())
        ORDER BY c.pos LIMIT 1""", (ids, order_id))
    if rider:
        query("INSERT INTO offers (order_id, rider_id, expires_at) VALUES (%s, %s, now() + interval '30 seconds')",
              (order_id, rider["id"]))
    later(order_id, 2)   # check again soon

def worker():   # runs in the background, never inside a request
    while True:
        try:
            due = r.zrangebyscore("dispatch", 0, time.time(), start=0, num=1)
            if due and r.zrem("dispatch", due[0]):
                try:
                    dispatch(int(due[0]))
                except Exception:
                    later(due[0], 3)
                    raise
            else:
                time.sleep(0.5)
        except Exception as e:
            print("dispatch error:", e, flush=True)
            time.sleep(1)

@app.get("/api/riders/{rider_id}/offers")
def rider_offers(rider_id: int, user=Depends(current_user)):
    if user["role"] != "rider" or user["sub"] != str(rider_id):
        raise HTTPException(403, "Not your offers")
    row = query("""SELECT json_agg(json_build_object('offer_id', id, 'order_id', order_id)) AS offers
                   FROM offers WHERE rider_id=%s AND status='OPEN' AND expires_at>now()""", (rider_id,))
    return {"offers": row["offers"] or []}

@app.post("/api/riders/{rider_id}/offers/{offer_id}/accept")
def accept_offer(rider_id: int, offer_id: int, user=Depends(current_user)):
    if user["role"] != "rider" or user["sub"] != str(rider_id):
        raise HTTPException(403, "Not your offer")
    # one transaction: everything succeeds, or nothing changes
        with pool.connection() as conn:
        rider = conn.execute("SELECT capacity FROM users WHERE id=%s FOR UPDATE", (rider_id,)).fetchone()
        offer = conn.execute("""UPDATE offers SET status='ACCEPTED' WHERE id=%s AND rider_id=%s
            AND status='OPEN' AND expires_at>now() RETURNING order_id""", (offer_id, rider_id)).fetchone()
        if not offer:
            raise HTTPException(409, "Offer expired or already used")
        load = conn.execute("SELECT count(*) AS n FROM orders WHERE rider_id=%s AND status IN ('READY','PICKED_UP')",
                            (rider_id,)).fetchone()["n"]
        if load >= rider["capacity"]:
            raise HTTPException(409, "You are at full capacity")
        order = conn.execute("""UPDATE orders SET rider_id=%s WHERE id=%s AND rider_id IS NULL
            AND status='READY' RETURNING id""", (rider_id, offer["order_id"])).fetchone()
        if not order:
            raise HTTPException(409, "Order already taken")
    return {"ok": True, "order_id": offer["order_id"]}

# after a restart, queue any order still waiting for a rider
query("SELECT 1")
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    for (waiting,) in conn.execute("SELECT id FROM orders WHERE status='READY' AND rider_id IS NULL"):
        later(waiting, 0)

for _ in range(4):   # four dispatch workers instead of one
    threading.Thread(target=worker, daemon=True).start()
# ========== LIVE TRACKING ==========
import asyncio, math
from fastapi.responses import StreamingResponse

def km_between(lat1, lng1, lat2, lng2):   # distance on the globe
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2 +
         math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))

def snapshot(order_id):
    o = query("""SELECT o.status, o.rider_id, s.lat AS rlat, s.lng AS rlng,
                        c.lat AS clat, c.lng AS clng
                 FROM orders o JOIN users s ON s.id = o.restaurant_id
                 JOIN users c ON c.id = o.customer_id WHERE o.id = %s""", (order_id,))
    pos = r.geopos("riders", str(o["rider_id"]))[0] if o["rider_id"] else None
    data = {"order_id": order_id, "status": o["status"], "rider": None, "eta_minutes": None}
    if pos:
        lng, lat = pos
        data["rider"] = {"lat": lat, "lng": lng, "online": is_online(o["rider_id"])}
        if None not in (o["rlat"], o["clat"]) and o["status"] in ("READY", "PICKED_UP"):
            if o["status"] == "PICKED_UP":
                km = km_between(lat, lng, o["clat"], o["clng"])
            else:   # rider goes to the restaurant first
                km = (km_between(lat, lng, o["rlat"], o["rlng"]) +
                      km_between(o["rlat"], o["rlng"], o["clat"], o["clng"]))
            data["eta_minutes"] = math.ceil(km * 3) + 1   # about 20 km per hour
    return data

@app.get("/api/orders/{order_id}/track")
def track(order_id: int, user=Depends(current_user)):
    find_order(order_id, user)   # only your own order
    async def events():
        while True:
            data = await asyncio.to_thread(snapshot, order_id)
            yield f"data: {json.dumps(data)}\n\n"
            if data["status"] in ("DELIVERED", "CANCELLED"):
                break
            await asyncio.sleep(2)
    return StreamingResponse(events(), media_type="text/event-stream")
    # ========== AI SUPPORT ==========
import httpx

# the database keeps a diary of every status change
query("""CREATE TABLE IF NOT EXISTS order_events (
    id SERIAL PRIMARY KEY, order_id INT, status TEXT, at TIMESTAMPTZ DEFAULT now())""")
query("""CREATE OR REPLACE FUNCTION log_order() RETURNS trigger AS $$
    BEGIN INSERT INTO order_events (order_id, status) VALUES (NEW.id, NEW.status); RETURN NEW; END
    $$ LANGUAGE plpgsql""")
query("""CREATE OR REPLACE TRIGGER order_log AFTER INSERT OR UPDATE OF status ON orders
    FOR EACH ROW EXECUTE FUNCTION log_order()""")

if os.environ.get("ADMIN_PASSWORD"):
    query("""INSERT INTO users (email, password_hash, role) VALUES ('admin@tomato.live', %s, 'admin')
             ON CONFLICT DO NOTHING""",
          (bcrypt.hashpw(os.environ["ADMIN_PASSWORD"].encode(), bcrypt.gensalt()).decode(),))

def order_facts(order_id):
    data = snapshot(order_id)
    row = query("""SELECT EXTRACT(EPOCH FROM now() - at)::float / 60 AS m FROM order_events
                   WHERE order_id=%s ORDER BY id DESC LIMIT 1""", (order_id,))
    paid = query("SELECT paid FROM orders WHERE id=%s", (order_id,))["paid"]
    mins = round(row["m"]) if row else 0
    status = data["status"]
    # the delay reason is decided by rules, not by the AI
    reason = "none"
    if status == "PLACED" and not paid:
        reason = "payment_pending"
    elif status in ("PLACED", "ACCEPTED") and mins > 20:
        reason = "restaurant_slow"
    elif status == "READY" and not data["rider"] and mins > 5:
        reason = "no_rider_available"
    elif status in ("READY", "PICKED_UP") and mins > 30:
        reason = "delivery_slow"
    return {"order_id": order_id, "status": status, "minutes_in_status": mins,
            "eta_minutes": data["eta_minutes"], "rider_assigned": data["rider"] is not None,
            "delay_reason": reason}

class Question(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    order_id: int | None = None

TOOLS = [{"type": "function", "function": {
    "name": "get_order_status", "description": "Real data about the customer's order",
    "parameters": {"type": "object", "properties": {}}}}]

def ask_ai(messages, choice):
    res = httpx.post("https://api.groq.com/openai/v1/chat/completions", timeout=20,
                     headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                     json={"model": "openai/gpt-oss-120b", "messages": messages,
                           "tools": TOOLS, "tool_choice": choice})
    res.raise_for_status()
    return res.json()["choices"][0]["message"]

@app.post("/api/support/ask")
def support(body: Question, user=Depends(current_user)):
    order_id = body.order_id
    if order_id is None:   # use the customer's latest order
        last = query("SELECT id FROM orders WHERE customer_id=%s ORDER BY id DESC LIMIT 1", (user["sub"],))
        if not last:
            return {"answer": "You have no orders yet.", "facts": None}
        order_id = last["id"]
    find_order(order_id, user)   # blocks other people's orders
    facts = order_facts(order_id)
    try:
        messages = [{"role": "system", "content": "You are food delivery support. Use only the tool data. Never guess. Be brief."},
                    {"role": "user", "content": body.question}]
        first = ask_ai(messages, "required")
        calls = first["tool_calls"]
        messages.append({"role": "assistant", "tool_calls": calls})
        for call in calls:
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(facts)})
        answer = ask_ai(messages, "none")["content"]
    except Exception as e:
        print("AI error:", e, flush=True)
        answer = f"Order {order_id} is {facts['status']}. Delay reason: {facts['delay_reason']}."
    return {"answer": answer, "facts": facts}

@app.get("/api/ops/delays")
def delays(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    row = query("SELECT array_agg(id) AS ids FROM (SELECT id FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED') ORDER BY id DESC LIMIT 50) t")
    return [f for f in map(order_facts, row["ids"] or []) if f["delay_reason"] != "none"]
  # ========== SPEED UP ==========
from psycopg_pool import ConnectionPool

# keep a few database connections open and reuse them
pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=2, max_size=10,
                      kwargs={"row_factory": dict_row, "prepare_threshold": None},
                      check=ConnectionPool.check_connection, open=True)

def query(sql, params=()):   # this newer version replaces the one at the top
    with pool.connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone() if cur.description else None

for _ in range(3):   # three more dispatch workers, four in total
    threading.Thread(target=worker, daemon=True).start()
