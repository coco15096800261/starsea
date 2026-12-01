"""Minimal self-hosted sync server for Starsea.

One user account (name + password) stores per-session records and a handful of
settings files. Passwords are PBKDF2-hashed; bearer tokens are random and stored
hashed. Last-write-wins per item — this is a personal multi-device sync, not a
collaboration server.

Run:  python -m mysync --host 127.0.0.1 --port 8787 --db mysync.db
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets as _secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

PBKDF2_ROUNDS = 200_000


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS).hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                pw_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tokens (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                user_id INTEGER NOT NULL,
                session_id TEXT NOT NULL,
                data TEXT NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, session_id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                data TEXT NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, name)
            );
            """
        )
        self._conn.commit()

    # -- users / tokens --------------------------------------------------------
    def register(self, username: str, password: str) -> int:
        with self._lock:
            if self._conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ValueError("username already exists")
            salt = _secrets.token_bytes(16)
            cur = self._conn.execute(
                "INSERT INTO users (username, pw_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                (username, _hash_password(password, salt), salt.hex(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def login(self, username: str, password: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            return None
        if _hash_password(password, bytes.fromhex(row["salt"])) != row["pw_hash"]:
            return None
        token = _secrets.token_hex(32)
        with self._lock:
            self._conn.execute(
                "INSERT INTO tokens (token_hash, user_id, created_at) VALUES (?, ?, ?)",
                (_token_hash(token), row["id"], time.time()),
            )
            self._conn.commit()
        return token

    def user_for_token(self, token: str) -> int | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT user_id FROM tokens WHERE token_hash=?", (_token_hash(token),)
            ).fetchone()
        return int(row["user_id"]) if row else None

    def revoke_token(self, token: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tokens WHERE token_hash=?", (_token_hash(token),))
            self._conn.commit()

    # -- sync ------------------------------------------------------------------
    def merge(
        self,
        user_id: int,
        sessions: dict[str, dict[str, Any]],
        settings: dict[str, dict[str, Any]],
        since: float,
    ) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            for sid, item in sessions.items():
                updated = float(item.get("updated_at") or 0)
                row = self._conn.execute(
                    "SELECT updated_at FROM sessions WHERE user_id=? AND session_id=?",
                    (user_id, sid),
                ).fetchone()
                if row and float(row["updated_at"]) >= updated:
                    continue  # server copy is at least as new
                self._conn.execute(
                    "INSERT INTO sessions (user_id, session_id, data, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(user_id, session_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                    (user_id, sid, json.dumps(item.get("record") or {}, ensure_ascii=False), updated),
                )
            for name, item in settings.items():
                updated = float(item.get("mtime") or 0)
                row = self._conn.execute(
                    "SELECT updated_at FROM settings WHERE user_id=? AND name=?",
                    (user_id, name),
                ).fetchone()
                if row and float(row["updated_at"]) >= updated:
                    continue
                self._conn.execute(
                    "INSERT INTO settings (user_id, name, data, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(user_id, name) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                    (user_id, name, json.dumps(item.get("data"), ensure_ascii=False), updated),
                )
            self._conn.commit()
            out_sessions = {
                r["session_id"]: {"updated_at": r["updated_at"], "record": json.loads(r["data"])}
                for r in self._conn.execute(
                    "SELECT session_id, data, updated_at FROM sessions WHERE user_id=? AND updated_at>?",
                    (user_id, since),
                )
            }
            out_settings = {
                r["name"]: {"updated_at": r["updated_at"], "data": json.loads(r["data"])}
                for r in self._conn.execute(
                    "SELECT name, data, updated_at FROM settings WHERE user_id=? AND updated_at>?",
                    (user_id, since),
                )
            }
        return {"sessions": out_sessions, "settings": out_settings, "now": now}


class Credentials(BaseModel):
    username: str
    password: str


class SyncBody(BaseModel):
    sessions: dict[str, Any] = {}
    settings: dict[str, Any] = {}
    since: float = 0.0


def create_app(db_path: str | Path) -> FastAPI:
    store = Store(db_path)
    app = FastAPI(title="Starsea self sync", docs_url=None, redoc_url=None)

    def auth(authorization: str | None = Header(default=None)) -> int:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="missing token")
        uid = store.user_for_token(authorization.split(" ", 1)[1].strip())
        if uid is None:
            raise HTTPException(status_code=401, detail="invalid token")
        return uid

    @app.get("/api/ping")
    def ping() -> dict[str, Any]:
        return {"ok": True, "service": "starsea-mysync"}

    @app.post("/api/register")
    def register(body: Credentials) -> dict[str, Any]:
        username = body.username.strip()
        if len(username) < 1 or len(body.password) < 6:
            raise HTTPException(status_code=400, detail="username required; password >= 6 chars")
        try:
            store.register(username, body.password)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True}

    @app.post("/api/login")
    def login(body: Credentials) -> dict[str, Any]:
        token = store.login(body.username.strip(), body.password)
        if token is None:
            raise HTTPException(status_code=401, detail="wrong username or password")
        return {"ok": True, "token": token}

    @app.post("/api/logout")
    def logout(authorization: str | None = Header(default=None), _: int = Depends(auth)) -> dict[str, Any]:
        if authorization:
            store.revoke_token(authorization.split(" ", 1)[1].strip())
        return {"ok": True}

    @app.post("/api/sync")
    def sync(body: SyncBody, uid: int = Depends(auth)) -> dict[str, Any]:
        return store.merge(uid, body.sessions, body.settings, body.since)

    return app


def main(argv: list[str] | None = None) -> None:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(prog="mysync")
    parser.add_argument("--host", default=os.environ.get("MYSYNC_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MYSYNC_PORT", "8787")))
    parser.add_argument("--db", default=os.environ.get("MYSYNC_DB", "mysync.db"))
    args = parser.parse_args(argv)
    uvicorn.run(create_app(args.db), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()