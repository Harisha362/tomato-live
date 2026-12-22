import os
from datetime import datetime, timedelta, timezone
from typing import Literal
import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field
from db import query

router = APIRouter(prefix="/api/auth")
bearer = HTTPBearer(auto_error=False)

class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=64)

class Register(Login):
    role: Literal["customer", "restaurant", "rider"]  # nobody can sign up as admin

def make_token(user):
    # A token is a signed ID card that expires in 1 day
    data = {"sub": str(user["id"]), "role": user["role"],
            "exp": datetime.now(timezone.utc) + timedelta(days=1)}
    return jwt.encode(data, os.environ["JWT_SECRET"], algorithm="HS256")

def current_user(cred=Depends(bearer)):
    if cred is None:
        raise HTTPException(401, "Token missing")
    try:
        return jwt.decode(cred.credentials, os.environ["JWT_SECRET"], algorithms=["HS256"])
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Token invalid or expired")

@router.post("/register", status_code=201)
def register(body: Register):
    # Never store the real password, only a scrambled "hash"
    hashed = bcrypt.hashpw(body.password.encode()[:72], bcrypt.gensalt()).decode()
    user = query("""INSERT INTO users (email, password_hash, role) VALUES (%s, %s, %s)
                    ON CONFLICT (email) DO NOTHING RETURNING id, role""",
                 (body.email, hashed, body.role))
    if user is None:
        raise HTTPException(409, "Email already registered")
    return {"token": make_token(user)}

@router.post("/login")
def login(body: Login):
    user = query("SELECT * FROM users WHERE email = %s", (body.email,))
    if not user or not bcrypt.checkpw(body.password.encode()[:72], user["password_hash"].encode()):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(user)}

@router.get("/me")
def me(user=Depends(current_user)):
    return {"id": user["sub"], "role": user["role"]}
