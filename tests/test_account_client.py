"""The account client against a live account service on an ephemeral port.

This is the contract the GUI depends on: login → status → profile write (mirrored
into prefs so the sidebar keeps working offline) → stats, where the numbers come
from this machine's own audit ledger. Nothing here talks to the internet.
"""

from __future__ import annotations

import threading
import time

import pytest

from coworker import account
from coworker.server.app import create_app as create_sidecar
from coworker.server.manager import SessionManager

# The service is its own project (../starsea-account). Install it next to this repo
# to run the contract test: `pip install -e ../starsea-account` (or PYTHONPATH it).
pytest.importorskip(
    "starsea_account",
    reason="account service not installed; see ../starsea-account",
)
from starsea_account.server import Store, create_app as create_account  # noqa: E402


def _start_account(db):
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(create_account(db), host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the account service never came up")
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"


def _login(client, base_url):
    return client.post(
        "/v1/account/login",
        json={"server": base_url, "username": "faping", "password": "hunter2-abc"},
    ).json()


def test_login_profile_and_stats_end_to_end(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("NO_PROXY", "*")  # a machine-level proxy would swallow localhost
    monkeypatch.setenv("STARSEA_STATE_DIR", str(tmp_path / "state"))

    account_db = tmp_path / "account.db"
    server, base_url = _start_account(account_db)
    try:
        Store(account_db).add_user("faping", "hunter2-abc")
        manager = SessionManager(data_dir=tmp_path / "data")
        client = TestClient(create_sidecar(manager))

        # one model round-trip today: 100 + 40 + 10 + 6 = 156 tokens
        manager.audit_store.append(
            {
                "stage": "usage",
                "status": "ok",
                "tokens_in": 100,
                "tokens_out": 40,
                "cache_read": 10,
                "cache_write": 6,
            }
        )

        assert client.get("/v1/account/status").json()["signed_in"] is False

        res = _login(client, base_url)
        assert res["ok"] is True and res["signed_in"] is True
        assert res["device"] == account.device_id()

        bad = client.post(
            "/v1/account/login",
            json={"server": base_url, "username": "faping", "password": "nope"},
        ).json()
        assert bad["ok"] is False and "密码" in bad["error"]

        saved = client.post(
            "/v1/account/profile",
            json={
                "nickname": "法平",
                "avatar": "data:image/webp;base64,AAAA",
                "label": "前端开发",
                "bio": "写界面的",
            },
        ).json()
        assert saved["ok"] is True and saved["profile"]["label"] == "前端开发"
        assert Store(account_db).profile(1)["nickname"] == "法平"
        # mirrored into prefs so the sidebar's account row works without the network
        prefs = manager.get_settings()
        assert prefs["display_name"] == "法平"
        assert prefs["avatar"].startswith("data:image/webp")

        stats = client.get("/v1/account/stats").json()
        assert stats["ok"] is True
        assert stats["total_1y"] == 156 and stats["peak_tokens"] == 156
        assert stats["streak_days"] == 1 and stats["active_days"] == 1
        assert stats["devices"] == 1

        assert client.post("/v1/account/logout").json()["signed_in"] is False
        # the sidebar's mirrored identity goes with the account
        assert manager.get_settings()["display_name"] == ""
        assert manager.get_settings()["avatar"] == ""
        assert client.get("/v1/account/stats").json()["ok"] is False
    finally:
        server.should_exit = True


def test_usage_push_is_idempotent_per_day(tmp_path, monkeypatch):
    """Re-pushing the same ledger must not double the account's totals."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("STARSEA_STATE_DIR", str(tmp_path / "state"))

    account_db = tmp_path / "account.db"
    server, base_url = _start_account(account_db)
    try:
        Store(account_db).add_user("faping", "hunter2-abc")
        manager = SessionManager(data_dir=tmp_path / "data")
        client = TestClient(create_sidecar(manager))
        manager.audit_store.append(
            {
                "stage": "usage",
                "status": "ok",
                "tokens_in": 10,
                "tokens_out": 5,
                "cache_read": 0,
                "cache_write": 0,
            }
        )
        assert _login(client, base_url)["ok"] is True
        first = client.get("/v1/account/stats").json()
        second = client.get("/v1/account/stats").json()
        assert first["total_1y"] == 15 == second["total_1y"]
    finally:
        server.should_exit = True
