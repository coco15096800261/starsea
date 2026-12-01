"""Self-hosted sync: sessions + settings files; secrets never leave the machine.

Auth state lives in the SecretStore under `mysync:auth`
({server, username, token, last_sync}) — the token is a secret by nature.
Settings sync is a strict whitelist (prefs.json, model_config.json,
persona_connections.json); secrets.json is structurally excluded.
Sessions ride the ConversationStore (coworker.db rows + conversations/*.jsonl).
Last-write-wins per item; there is no merge of concurrent message edits.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from .conversations import ConversationStore
from .secrets import SecretStore, state_dir
from .sessions import SessionRecord

PROFILE = "mysync:auth"
SETTINGS_FILES = ("prefs.json", "model_config.json", "persona_connections.json")
TIMEOUT = 30.0


def _auth(secrets: SecretStore) -> dict[str, Any]:
    return dict(secrets.get(PROFILE) or {})


def status(secrets: SecretStore) -> dict[str, Any]:
    a = _auth(secrets)
    return {
        "configured": bool(a.get("token")),
        "server": a.get("server", ""),
        "username": a.get("username", ""),
        "last_sync": a.get("last_sync") or 0,
    }


def login(
    secrets: SecretStore,
    server: str,
    username: str,
    password: str,
    register: bool = False,
) -> dict[str, Any]:
    server = (server or "").strip().rstrip("/")
    username = (username or "").strip()
    if not server or not username or not password:
        raise RuntimeError("服务器地址、用户名、密码都要填写")
    with httpx.Client(timeout=TIMEOUT) as client:
        if register:
            res = client.post(
                f"{server}/api/register",
                json={"username": username, "password": password},
            )
            if res.status_code == 409:
                raise RuntimeError("用户名已存在")
            if res.status_code >= 400:
                raise RuntimeError(f"注册失败：{res.text[:200]}")
        res = client.post(
            f"{server}/api/login",
            json={"username": username, "password": password},
        )
        if res.status_code == 401:
            raise RuntimeError("用户名或密码错误")
        res.raise_for_status()
        token = str(res.json().get("token") or "")
    if not token:
        raise RuntimeError("服务器没有返回 token")
    secrets.put(PROFILE, {"server": server, "username": username, "token": token, "last_sync": 0})
    return status(secrets)


def logout(secrets: SecretStore) -> dict[str, Any]:
    a = _auth(secrets)
    if a.get("server") and a.get("token"):
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                client.post(
                    f"{a['server']}/api/logout",
                    headers={"Authorization": f"Bearer {a['token']}"},
                )
        except Exception:
            pass  # local logout wins even if the server is unreachable
    secrets.put(PROFILE, {})
    return status(secrets)


def _epoch_of_db_timestamp(text: Optional[str]) -> float:
    if not text:
        return 0.0
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def _local_session_epochs(store: ConversationStore) -> dict[str, float]:
    with store._lock:
        rows = store._conn.execute(
            "SELECT session_id, updated_at FROM sessions"
        ).fetchall()
    return {r["session_id"]: _epoch_of_db_timestamp(r["updated_at"]) for r in rows}


def _collect_settings(base: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name in SETTINGS_FILES:
        path = base / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        out[name] = {"mtime": path.stat().st_mtime, "data": data}
    return out


def _apply_settings(base: Path, items: dict[str, dict[str, Any]]) -> int:
    applied = 0
    for name, item in items.items():
        if name not in SETTINGS_FILES:
            continue  # server can never widen what we write
        path = base / name
        local_mtime = path.stat().st_mtime if path.exists() else 0.0
        if float(item.get("updated_at") or 0) <= local_mtime:
            continue
        path.write_text(
            json.dumps(item.get("data"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        ts = float(item["updated_at"])
        import os

        os.utime(path, (ts, ts))
        applied += 1
    return applied


def sync(
    secrets: SecretStore,
    store: ConversationStore,
    base: Optional[Path] = None,
) -> dict[str, Any]:
    a = _auth(secrets)
    if not a.get("token") or not a.get("server"):
        raise RuntimeError("尚未登录同步服务")
    base = base or state_dir()
    since = float(a.get("last_sync") or 0)

    # Push: everything that changed locally since the last sync.
    local_epochs = _local_session_epochs(store)
    sessions: dict[str, dict[str, Any]] = {}
    for sid, epoch in local_epochs.items():
        if epoch <= since:
            continue
        record = store.load(sid)
        if record is None:
            continue
        sessions[sid] = {"updated_at": epoch, "record": asdict(record)}
    settings = {k: v for k, v in _collect_settings(base).items() if v["mtime"] > since}

    with httpx.Client(timeout=120.0) as client:
        res = client.post(
            f"{a['server']}/api/sync",
            headers={"Authorization": f"Bearer {a['token']}"},
            json={"sessions": sessions, "settings": settings, "since": since},
        )
        if res.status_code == 401:
            raise RuntimeError("同步服务拒绝了 token，请重新登录")
        res.raise_for_status()
        payload = res.json()

    # Pull: apply anything the server has newer than our last sync.
    pulled_sessions = 0
    known_fields = {f.name for f in fields(SessionRecord)}
    remote_epochs = _local_session_epochs(store)
    for sid, item in (payload.get("sessions") or {}).items():
        updated = float(item.get("updated_at") or 0)
        if updated <= remote_epochs.get(sid, 0.0):
            continue
        record_data = item.get("record") or {}
        clean = {k: v for k, v in record_data.items() if k in known_fields}
        clean["session_id"] = sid
        try:
            record = SessionRecord(**clean)
        except TypeError:
            continue
        store.save(record, touch=False)
        with store._lock:
            store._conn.execute(
                "UPDATE sessions SET updated_at=? WHERE session_id=?",
                (item.get("updated_at"), sid),
            )
            store._conn.commit()
        pulled_sessions += 1
    pulled_settings = _apply_settings(base, payload.get("settings") or {})

    now = float(payload.get("now") or time.time())
    a["last_sync"] = now
    secrets.put(PROFILE, a)
    return {
        "ok": True,
        "pushed_sessions": len(sessions),
        "pushed_settings": len(settings),
        "pulled_sessions": pulled_sessions,
        "pulled_settings": pulled_settings,
        "last_sync": now,
    }