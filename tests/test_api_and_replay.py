import asyncio

import httpx

from demo.shop import create_app
from timemachine import replay as replay_mod
from timemachine.recorder import RecorderMiddleware
from tests.conftest import H


def rec(**kw):
    base = {"session": "s1", "method": "GET", "path": "/products/1", "status": 200,
            "resp_body": '{"id": 1, "name": "Product 1", "category": "books", "price": 110, "in_stock": true}'}
    return {**base, **kw}


def test_ingest_requires_token(client):
    assert client.post("/ingest", json=rec()).status_code == 401
    assert client.post("/ingest", json=rec(), headers=H).status_code == 201


def test_ingest_masks_secrets(client):
    from timemachine.db import SessionLocal
    from timemachine.models import Recording
    client.post("/ingest", json=rec(req_headers={"Authorization": "Bearer real"}, req_body='{"password":"x"}'), headers=H)
    r = SessionLocal().query(Recording).one()
    assert r.req_headers["Authorization"] == "***" and "x" not in r.req_body


def test_sessions_and_batch(client):
    assert client.post("/ingest/batch", json=[rec(), rec(session="s2")], headers=H).json()["count"] == 2
    assert {s["session"] for s in client.get("/sessions", headers=H).json()} == {"s1", "s2"}


def test_replay_unknown_session_404(client):
    r = client.post("/replays", json={"session": "nope", "target_url": "http://x"}, headers=H)
    assert r.status_code == 404


def _use_app_as_target(monkeypatch, target_app):
    orig = replay_mod._replay_all

    async def patched(recs, target, extra, transport=None):
        return await orig(recs, target, extra, httpx.ASGITransport(app=target_app))

    monkeypatch.setattr(replay_mod, "_replay_all", patched)


def test_replay_against_v1_finds_nothing(client, monkeypatch):
    _use_app_as_target(monkeypatch, create_app("v1"))
    client.post("/ingest", json=rec(), headers=H)
    rid = client.post("/replays", json={"session": "s1", "target_url": "http://shop"}, headers=H).json()["id"]
    rp = client.get(f"/replays/{rid}", headers=H).json()
    assert rp["status"] == "done" and rp["breaking"] == 0 and rp["total"] == 1


def test_replay_against_v2_finds_breaking(client, monkeypatch):
    _use_app_as_target(monkeypatch, create_app("v2"))
    client.post("/ingest", json=rec(), headers=H)
    rid = client.post("/replays", json={"session": "s1", "target_url": "http://shop"}, headers=H).json()["id"]
    rp = client.get(f"/replays/{rid}", headers=H).json()
    assert rp["breaking"] == 1 and "in_stock" in rp["summary"] and "price" in rp["summary"]
    rows = client.get(f"/replays/{rid}/results?verdict=breaking", headers=H).json()
    assert {c["kind"] for c in rows[0]["changes"]} >= {"field_removed", "type_changed", "field_added"}
    html = client.get(f"/replays/{rid}/report.html?token=t0k")
    assert html.status_code == 200 and "breaking" in html.text
    assert client.get(f"/replays/{rid}/report.html").status_code == 401


def test_recorder_middleware_ships_to_collector(client):
    shop = create_app("v1")
    collector = httpx.ASGITransport(app=client.app)
    mw = RecorderMiddleware(shop, collector_url="http://tm", token="t0k", session="mw", transport=collector)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mw), base_url="http://shop") as c:
            r = await c.post("/orders", json={"product_id": 3, "qty": 2})
            assert r.status_code == 201
            await c.get("/health")  # excluded
        await mw.flush()

    asyncio.run(go())
    s = client.get("/sessions", headers=H).json()
    assert s == [{"session": "mw", "recordings": 1, "last_recorded": s[0]["last_recorded"]}]


def test_recorder_never_breaks_app_when_collector_down():
    mw = RecorderMiddleware(create_app("v1"), collector_url="http://127.0.0.1:1", token="x", session="s")

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mw), base_url="http://shop") as c:
            assert (await c.get("/products/1")).status_code == 200
        await mw.flush()

    asyncio.run(go())
