import os
import psycopg
from psycopg.rows import dict_row

def query(sql, params=()):
    """Run one SQL command and return the first row, if any."""
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone() if cur.description else None

def init_db():
    query("""CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL)""")
