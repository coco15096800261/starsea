"""Self-hosted account client: login, profile fields, per-day token totals.

Auth state lives in the SecretStore under `account:auth` = {server, username,
token, last_push}. What leaves the machine is a handful of display fields plus one
integer per day — never conversations, never model keys, never OAuth tokens.

The numbers come from the audit ledger (`audit_events`, stage "usage"), which is
never pruned; the 90-day `turn_usage` ledger in recordings.db cannot span a year.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Optional

import httpx

from .secrets import SecretStore, state_dir

PROFILE = "account:auth"
TIMEOUT = 20.0
STAT_WINDOW_DAYS = 365


def _auth(secrets: SecretStore) -> dict[str, Any]:
    return dict(secrets.get(PROFILE) or {})


def device_id() -> str:
    """A stable per-installation key, so the server can add up days from several
    machines without double counting one machine's re-pushes."""
    return hashlib.sha256(str(state_dir()).encode()).hexdigest()[:12]


def status(secrets: SecretStore) -> dict[str, Any]:
    a = _auth(secrets)
    return {
        "signed_in": bool(a.get("token")),
        "server": a.get("server", ""),
        "account": a.get("username", ""),
        "last_push": a.get("last_push") or 0,
        "device": device_id(),
    }


def _headers(a: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {a.get('token', '')}"}


def register(secrets: SecretStore, server: str, username: str, password: str, invite: str) -> dict[str, Any]:
    """Open an account with an invite code. The code is what keeps a service that
    faces the network from handing out accounts to whoever asks."""
    server = (server or "").strip().rstrip("/")
    username = (username or "").strip()
    if not server or not username or not password:
        raise RuntimeError("服务器地址、账号、密码都要填写")
    if not (invite or "").strip():
        raise RuntimeError("需要邀请码")
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.post(
            f"{server}/api/register",
            json={"username": username, "password": password, "invite": invite.strip()},
        )
    if res.status_code == 409:
        raise RuntimeError("账号已存在，或邀请码已被用过")
    if res.status_code == 403:
        raise RuntimeError("邀请码不对")
    if res.status_code >= 400:
        raise RuntimeError(f"注册失败：{res.text[:200]}")
    return {"ok": True}


def login(secrets: SecretStore, server: str, username: str, password: str) -> dict[str, Any]:
    server = (server or "").strip().rstrip("/")
    username = (username or "").strip()
    if not server or not username or not password:
        raise RuntimeError("服务器地址、账号、密码都要填写")
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.post(f"{server}/api/login", json={"username": username, "password": password})
    if res.status_code == 401:
        raise RuntimeError("账号或密码不对")
    res.raise_for_status()
    token = str(res.json().get("token") or "")
    if not token:
        raise RuntimeError("服务器没有返回 token")
    secrets.put(PROFILE, {"server": server, "username": username, "token": token, "last_push": 0})
    return status(secrets)


def logout(secrets: SecretStore) -> dict[str, Any]:
    a = _auth(secrets)
    if a.get("server") and a.get("token"):
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                client.post(f"{a['server']}/api/logout", headers=_headers(a))
        except Exception:  # noqa: BLE001 — local sign-out stands even if the server is unreachable
            pass
    secrets.put(PROFILE, {})
    return status(secrets)


def me(secrets: SecretStore) -> dict[str, Any]:
    a = _auth(secrets)
    if not a.get("token"):
        return {}
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.get(f"{a['server']}/api/me", headers=_headers(a))
    if res.status_code == 401:
        raise RuntimeError("账号服务拒绝了 token，请重新登录")
    res.raise_for_status()
    return dict(res.json() or {})


def set_profile(
    secrets: SecretStore,
    nickname: Optional[str],
    avatar: Optional[str],
    label: Optional[str],
    bio: Optional[str],
) -> dict[str, Any]:
    """Write the display fields to the account. The username is never sent — the
    account stays what it is."""
    a = _auth(secrets)
    if not a.get("token"):
        raise RuntimeError("尚未登录账号服务")
    body = {"nickname": nickname, "avatar": avatar, "label": label, "bio": bio}
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.post(f"{a['server']}/api/profile", headers=_headers(a), json=body)
    if res.status_code == 400:
        raise RuntimeError(str(res.json().get("detail") or res.text[:200]))
    res.raise_for_status()
    return dict(res.json() or {})


def push_usage(secrets: SecretStore, days: list[dict[str, Any]]) -> dict[str, Any]:
    """Send this machine's per-day token totals. Idempotent: the server keys them by
    (account, device, day), so re-pushing replaces rather than adds."""
    a = _auth(secrets)
    if not a.get("token"):
        raise RuntimeError("尚未登录账号服务")
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.post(
            f"{a['server']}/api/usage",
            headers=_headers(a),
            json={"device": device_id(), "days": days},
        )
    if res.status_code == 401:
        raise RuntimeError("账号服务拒绝了 token，请重新登录")
    res.raise_for_status()
    a["last_push"] = time.time()
    secrets.put(PROFILE, a)
    return dict(res.json() or {})


def stats(secrets: SecretStore, days: list[dict[str, Any]]) -> dict[str, Any]:
    """Refresh this device's numbers, then read the account's totals back."""
    push_usage(secrets, days)
    a = _auth(secrets)
    with httpx.Client(timeout=TIMEOUT) as client:
        res = client.get(f"{a['server']}/api/stats", headers=_headers(a))
    if res.status_code == 401:
        raise RuntimeError("账号服务拒绝了 token，请重新登录")
    res.raise_for_status()
    return dict(res.json() or {})
