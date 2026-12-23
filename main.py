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
def query(sql, params=()):
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone() if cur.description else None

query("""CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL)""")

app = FastAPI(title="Tomato Live")
bearer = HTTPBearer()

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
