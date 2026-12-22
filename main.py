from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
import auth
from db import init_db

@asynccontextmanager
async def lifespan(app):
    init_db()   # create tables when the server starts
    yield

app = FastAPI(title="Tomato Live", lifespan=lifespan)
app.include_router(auth.router)

def error(status, message):   # every error looks the same
    return JSONResponse({"error": {"code": status, "message": message}}, status_code=status)

@app.exception_handler(HTTPException)
def http_error(request, exc):
    return error(exc.status_code, exc.detail)

@app.exception_handler(RequestValidationError)
def validation_error(request, exc):
    first = exc.errors()[0]
    return error(422, f"{first['loc'][-1]}: {first['msg']}")

@app.get("/health")
def health():
    return {"status": "ok"}
