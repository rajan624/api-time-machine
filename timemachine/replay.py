import asyncio
import time

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from timemachine.config import get_settings
from timemachine.diffing import diff_responses
from timemachine.explainer import summarize
from timemachine.masking import MASK
from timemachine.models import Recording, Replay, ReplayResult

SKIP_HEADERS = {"host", "content-length", "connection", "accept-encoding"}


def _headers(rec: Recording, extra: dict) -> dict:
    h = {k: v for k, v in (rec.req_headers or {}).items() if k.lower() not in SKIP_HEADERS and v != MASK}
    h.update(extra)  # e.g. a test-environment token, because real tokens were masked
    return h


async def _send(client: httpx.AsyncClient, sem: asyncio.Semaphore, rec: Recording, extra: dict):
    async with sem:
        t0 = time.perf_counter()
        try:
            r = await client.request(rec.method, rec.path, headers=_headers(rec, extra),
                                     content=rec.req_body.encode() if rec.req_body else None)
            return rec, r.status_code, r.text, (time.perf_counter() - t0) * 1000
        except httpx.HTTPError:
            return rec, None, None, None


async def _replay_all(recs, target, extra, transport=None):
    s = get_settings()
    sem = asyncio.Semaphore(s.replay_concurrency)
    async with httpx.AsyncClient(base_url=target, timeout=s.replay_timeout_seconds, transport=transport) as client:
        return await asyncio.gather(*(_send(client, sem, r, extra) for r in recs))


def run_replay(db: Session, replay_id: int, extra_headers: dict | None = None, transport=None) -> Replay:
    """transport lets tests replay against an in-process ASGI app."""
    s = get_settings()
    rp = db.get(Replay, replay_id)
    rp.status = "running"
    db.commit()
    t0 = time.perf_counter()
    try:
        recs = db.scalars(select(Recording).where(Recording.session == rp.session).order_by(Recording.id)).all()
        results = asyncio.run(_replay_all(recs, rp.target_url, extra_headers or {}, transport))
        counts = {"breaking": 0, "suspicious": 0, "safe": 0, "same": 0}
        items = []
        for rec, status, body, ms in results:
            verdict, changes = diff_responses(rec.status, rec.resp_body, status, body, rec.latency_ms, ms or 0,
                                              rp.ignore_paths, s.latency_factor, s.latency_min_ms)
            counts[verdict] += 1
            db.add(ReplayResult(replay_id=rp.id, recording_id=rec.id, new_status=status, new_body=body,
                                new_latency_ms=ms, verdict=verdict, changes=changes))
            if changes:
                items.append({"method": rec.method, "path": rec.path, "changes": changes})
        rp.total = len(recs)
        rp.breaking, rp.suspicious, rp.safe = counts["breaking"], counts["suspicious"], counts["safe"]
        rp.summary, rp.summary_mode = summarize(items)
        rp.status = "done"
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        rp = db.get(Replay, replay_id)
        rp.status, rp.error = "failed", str(exc)[:500]
    rp.duration_s = round(time.perf_counter() - t0, 3)
    db.commit()
    return rp
