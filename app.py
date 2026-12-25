"""Local event delivery lab. The receiver is simulated, with no outbound requests."""

import sqlite3
from pathlib import Path
from contextlib import contextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

BASE = Path(__file__).parent
DB = BASE / "events.sqlite3"
app = FastAPI(title="Relay Desk", version="1.0")
MAX_TRIES = 3


class Event(BaseModel):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    topic: Literal["order.created", "booking.updated", "invoice.paid"]
    scenario: Literal["ok", "timeout", "reject"]


@contextmanager
def db(write=False):
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
    finally:
        conn.close()


def attempt(conn, key):
    event = conn.execute("SELECT * FROM events WHERE key=?", (key,)).fetchone()
    if not event:
        raise HTTPException(404, "Событие не найдено")
    if event["status"] != "retry":
        raise HTTPException(409, "Повтор недоступен")
    number = event["tries"] + 1
    code = {"ok": 200, "timeout": 504 if number == 1 else 200, "reject": 503}[
        event["scenario"]
    ]
    state = "sent" if code == 200 else "failed" if number >= MAX_TRIES else "retry"
    conn.execute(
        "INSERT INTO attempts(key,number,code) VALUES(?,?,?)", (key, number, code)
    )
    conn.execute("UPDATE events SET tries=?,status=? WHERE key=?", (number, state, key))
    return {"key": key, "status": state, "code": code, "attempt": number}


def insert(conn, event):
    conn.execute(
        "INSERT INTO events(key,topic,scenario) VALUES(?,?,?)",
        (event.key, event.topic, event.scenario),
    )
    return attempt(conn, event.key)


def init():
    with db(True) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, topic TEXT NOT NULL,
            scenario TEXT NOT NULL, tries INTEGER DEFAULT 0, status TEXT DEFAULT 'retry')"""
        )
        conn.execute("""CREATE TABLE IF NOT EXISTS attempts (
            key TEXT REFERENCES events(key), number INTEGER, code INTEGER,
            created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(key,number))""")
        if not conn.execute("SELECT 1 FROM events LIMIT 1").fetchone():
            for i, scenario in enumerate(
                [
                    "ok",
                    "ok",
                    "timeout",
                    "reject",
                    "ok",
                    "ok",
                    "timeout",
                    "ok",
                    "timeout",
                ]
            ):
                key = f"evt_{1040+i}"
                insert(
                    conn,
                    Event(
                        key=key,
                        topic=["order.created", "invoice.paid", "booking.updated"][
                            i % 3
                        ],
                        scenario=scenario,
                    ),
                )
                if scenario == "reject":
                    attempt(conn, key)
                    attempt(conn, key)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(BASE / "index.html")


@app.get("/events")
def events():
    with db() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT key,topic,status,tries FROM events ORDER BY id DESC LIMIT 100"
            )
        ]


@app.get("/events/{key}/history")
def history(key: str):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM attempts WHERE key=? ORDER BY number", (key,)
        ).fetchall()
        if not rows:
            raise HTTPException(404, "Событие не найдено")
        return [dict(row) for row in rows]


@app.post("/events", status_code=201)
def create(event: Event, response: Response):
    with db(True) as conn:
        old = conn.execute("SELECT * FROM events WHERE key=?", (event.key,)).fetchone()
        if old:
            if (old["topic"], old["scenario"]) != (event.topic, event.scenario):
                raise HTTPException(409, "Ключ уже занят другим событием")
            response.status_code = 200
            return {"key": event.key, "duplicate": True, "status": old["status"]}
        return insert(conn, event)


@app.post("/events/{key}/retry")
def retry(key: str):
    with db(True) as conn:
        return attempt(conn, key)


def create_app():
    init()
    return app
