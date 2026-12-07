"""Drop-in ASGI middleware for the API you want to protect (FastAPI, Starlette, Django ASGI).

    from timemachine.recorder import RecorderMiddleware
    app.add_middleware(RecorderMiddleware, collector_url="http://localhost:9000",
                       token="dev-ingest-token", session="prod-2026-12-08")

It copies each request/response and sends it to the collector in the background.
If the collector is down, the app is NOT affected: the recording is dropped.
"""
import asyncio
import random
import time

import httpx


class RecorderMiddleware:
    def __init__(self, app, collector_url: str, token: str, session: str, sample_rate: float = 1.0,
                 exclude_prefixes: tuple[str, ...] = ("/health", "/docs", "/openapi.json"),
                 max_body_bytes: int = 256_000, transport=None):
        self.app = app
        self.url = collector_url.rstrip("/") + "/ingest"
        self.token, self.session, self.sample_rate = token, session, sample_rate
        self.exclude, self.max_body = exclude_prefixes, max_body_bytes
        self._client = httpx.AsyncClient(timeout=2, transport=transport)
        self._pending: set[asyncio.Task] = set()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(self.exclude) or random.random() > self.sample_rate:
            return await self.app(scope, receive, send)

        req_body = bytearray()

        async def recv():
            msg = await receive()
            if msg["type"] == "http.request" and len(req_body) < self.max_body:
                req_body.extend(msg.get("body", b""))
            return msg

        status, resp_headers, resp_body = 0, {}, bytearray()

        async def snd(msg):
            nonlocal status, resp_headers
            if msg["type"] == "http.response.start":
                status = msg["status"]
                resp_headers = {k.decode(): v.decode() for k, v in msg.get("headers", [])}
            elif msg["type"] == "http.response.body" and len(resp_body) < self.max_body:
                resp_body.extend(msg.get("body", b""))
            await send(msg)

        t0 = time.perf_counter()
        await self.app(scope, recv, snd)
        qs = scope.get("query_string", b"").decode()
        payload = {
            "session": self.session, "method": scope["method"],
            "path": scope["path"] + (f"?{qs}" if qs else ""),
            "req_headers": {k.decode(): v.decode() for k, v in scope.get("headers", [])},
            "req_body": req_body.decode(errors="ignore") or None,
            "status": status, "resp_headers": resp_headers,
            "resp_body": resp_body.decode(errors="ignore") or None,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
        task = asyncio.create_task(self._ship(payload))  # never block the user's response
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _ship(self, payload):
        try:
            await self._client.post(self.url, json=payload, headers={"X-API-Token": self.token})
        except httpx.HTTPError:
            pass

    async def flush(self):
        """Wait for in-flight recordings (used in tests / graceful shutdown)."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)
