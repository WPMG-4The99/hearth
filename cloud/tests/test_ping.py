"""POST /v1/ping: token auth, persistence, list/ack, and live hub delivery."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_hub import connect, hello, sign_up

from nanomuse_cloud.api import create_app
from nanomuse_cloud.config import Settings
from nanomuse_cloud.db import Database
from nanomuse_cloud.senders import LogSender
from nanomuse_cloud.service import Cloud

PING = {"Authorization": "Bearer ping-secret"}


def make_client(**extra) -> TestClient:
    settings = Settings(
        database=":memory:",
        secret="test-secret",
        public_base="http://cloud.test",
        households="cap@example.com|gwen@example.com",
        household_admins="cap@example.com",
        admin_token="admin-test",
        hearth_ping_token=extra.pop("hearth_ping_token", "ping-secret"),
        **extra,
    )
    sender = LogSender()
    cloud = Cloud(settings, Database(":memory:"), sender)
    app = create_app(settings, cloud)
    client = TestClient(app)
    client.sender = sender
    return client


@pytest.fixture
def client():
    with make_client() as c:
        yield c


def _auth(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _join(ws, kind: str, device_id: str, name: str) -> None:
    ws.send_json(hello(kind, device_id, name, actions=("info",)))
    welcome = ws.receive_json()
    assert welcome["type"] == "welcome"
    devices = ws.receive_json()
    assert devices["type"] == "devices"


def test_ping_auth_missing_wrong_unset_and_valid(client):
    sign_up(client, "cap@example.com")
    missing = client.post("/v1/ping", json={"message": "come here"})
    assert missing.status_code == 401 and missing.json()["error"]["code"] == "bad_token"
    wrong = client.post("/v1/ping", headers={"Authorization": "Bearer nope"}, json={"message": "come here"})
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "bad_token"
    header_ok = client.post("/v1/ping", headers={"X-Hearth-Ping-Token": "ping-secret"}, json={"message": "come here"})
    assert header_ok.status_code == 200, header_ok.text
    valid = client.post("/v1/ping", headers=PING, json={"message": "the kettle", "title": "Gunner", "priority": "urgent"})
    assert valid.status_code == 200, valid.text
    body = valid.json()
    assert body["saved"] is True and body["delivered"] is False
    assert body["ping"]["message"] == "the kettle" and body["ping"]["title"] == "Gunner"
    assert body["ping"]["priority"] == "urgent" and body["ping"]["acked"] is False

    with make_client(hearth_ping_token="") as off:
        sign_up(off, "cap@example.com")
        disabled = off.post("/v1/ping", headers=PING, json={"message": "come here"})
        assert disabled.status_code == 503 and disabled.json()["error"]["code"] == "ping_disabled"
        bare = off.post("/v1/ping", json={"message": "come here"})
        assert bare.status_code == 503 and bare.json()["error"]["code"] == "ping_disabled"


def test_ping_token_cannot_open_admin_or_account_routes(client):
    key = sign_up(client, "cap@example.com")
    refused = client.get("/v1/admin/accounts", headers={"X-Admin-Token": "ping-secret"})
    assert refused.status_code == 401
    as_account = client.get("/v1/me", headers=PING)
    assert as_account.status_code == 401
    listed = client.get("/v1/pings", headers=_auth(key))
    assert listed.status_code == 200
    ping_list = client.get("/v1/pings", headers=PING)
    assert ping_list.status_code == 401


def test_ping_persists_lists_and_acks_for_the_target_only(client):
    key_cap = sign_up(client, "cap@example.com")
    key_gwen = sign_up(client, "gwen@example.com")
    sent = client.post("/v1/ping", headers=PING, json={"message": "look at the map", "target": "gwen"})
    assert sent.status_code == 200, sent.text
    ping_id = sent.json()["ping"]["id"]

    caps = client.get("/v1/pings", headers=_auth(key_cap)).json()["pings"]
    assert caps == []
    gwens = client.get("/v1/pings?unacked=true", headers=_auth(key_gwen)).json()["pings"]
    assert [row["id"] for row in gwens] == [ping_id]
    assert gwens[0]["message"] == "look at the map"

    stolen = client.post(f"/v1/pings/{ping_id}/ack", headers=_auth(key_cap))
    assert stolen.status_code == 404 and stolen.json()["error"]["code"] == "no_ping"

    acked = client.post(f"/v1/pings/{ping_id}/ack", headers=_auth(key_gwen))
    assert acked.status_code == 200, acked.text
    assert acked.json()["ping"]["acked"] is True
    left = client.get("/v1/pings?unacked=true", headers=_auth(key_gwen)).json()["pings"]
    assert left == []
    still = client.get("/v1/pings", headers=_auth(key_gwen)).json()["pings"]
    assert still[0]["id"] == ping_id and still[0]["acked"] is True


def test_default_target_is_the_household_admin(client):
    sign_up(client, "gwen@example.com")
    missing_admin = client.post("/v1/ping", headers=PING, json={"message": "cap?"})
    assert missing_admin.status_code == 404 and missing_admin.json()["error"]["code"] == "no_target"
    key_cap = sign_up(client, "cap@example.com")
    sent = client.post("/v1/ping", headers=PING, json={"message": "cap?"})
    assert sent.status_code == 200, sent.text
    rows = client.get("/v1/pings", headers=_auth(key_cap)).json()["pings"]
    assert rows[0]["message"] == "cap?"
    stranger = client.post("/v1/ping", headers=PING, json={"message": "no", "target": "other@example.com"})
    assert stranger.status_code == 404


def test_live_hub_delivery_and_reconnect_replays_unacked(client):
    key_cap = sign_up(client, "cap@example.com")
    sign_up(client, "gwen@example.com")
    with connect(client, key_cap) as phone:
        _join(phone, "phone", "phone-cap", "Cap")
        sent = client.post("/v1/ping", headers=PING, json={"message": "answer the radio", "priority": "high"})
        assert sent.status_code == 200, sent.text
        assert sent.json()["delivered"] is True
        frame = phone.receive_json()
        assert frame["type"] == "ping_alert"
        assert frame["message"] == "answer the radio" and frame["id"] == sent.json()["ping"]["id"]
        ping_id = frame["id"]

    with connect(client, key_cap) as again:
        again.send_json(hello("phone", "phone-cap", "Cap", actions=("info",)))
        assert again.receive_json()["type"] == "welcome"
        assert again.receive_json()["type"] == "devices"
        replay = again.receive_json()
        assert replay["type"] == "ping_alert" and replay["id"] == ping_id
        ack = client.post(f"/v1/pings/{ping_id}/ack", headers=_auth(key_cap))
        assert ack.status_code == 200
        heard = again.receive_json()
        assert heard == {"type": "ping_ack", "id": ping_id}

    with connect(client, key_cap) as quiet:
        quiet.send_json(hello("phone", "phone-cap", "Cap", actions=("info",)))
        assert quiet.receive_json()["type"] == "welcome"
        assert quiet.receive_json()["type"] == "devices"
        quiet.send_json({"type": "ping"})
        assert quiet.receive_json()["type"] == "pong"


def test_bad_priority_and_empty_message(client):
    sign_up(client, "cap@example.com")
    empty = client.post("/v1/ping", headers=PING, json={"message": "  "})
    assert empty.status_code == 400
    bad = client.post("/v1/ping", headers=PING, json={"message": "hi", "priority": "loud"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "bad_priority"
