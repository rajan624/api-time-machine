from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from timemachine.config import get_settings
from timemachine.db import get_db, init_db
from timemachine.masking import mask_body, mask_headers
from timemachine.models import Recording, Replay, ReplayResult
from timemachine.report import render_html
from timemachine.tasks import replay_task


@asynccontextmanager
async def lifespan(_):
    init_db()
    yield


app = FastAPI(title="API Time Machine", version="1.0.0", lifespan=lifespan,
              description="Record real API traffic, replay it on a new version, find breaking changes.")


def require_token(x_api_token: str = Header(default="")):
    if x_api_token != get_settings().ingest_token:
        raise HTTPException(401, "Missing or wrong X-API-Token")


class RecordingIn(BaseModel):
    session: str = Field(min_length=1, max_length=100)
    method: str = Field(pattern=r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)$")
    path: str = Field(min_length=1, max_length=2000)
    req_headers: dict = {}
    req_body: str | None = None
    status: int = Field(ge=100, le=599)
    resp_headers: dict = {}
    resp_body: str | None = None
    latency_ms: float = 0


class ReplayIn(BaseModel):
    session: str
    target_url: str = Field(pattern=r"^https?://")
    ignore_paths: list[str] = Field(default_factory=list, description="e.g. $.created_at, $.items[*].id")
    extra_headers: dict = Field(default_factory=dict, description="added to every replayed request")


@app.get("/health")
def health():
    return {"status": "ok"}


def _store(db: Session, r: RecordingIn):
    db.add(Recording(session=r.session, method=r.method, path=r.path,
                     req_headers=mask_headers(r.req_headers), req_body=mask_body(r.req_body),
                     status=r.status, resp_headers=mask_headers(r.resp_headers),
                     resp_body=mask_body(r.resp_body), latency_ms=r.latency_ms))


@app.post("/ingest", status_code=201, dependencies=[Depends(require_token)])
def ingest(body: RecordingIn, db: Session = Depends(get_db)):
    _store(db, body)
    db.commit()
    return {"ok": True}


@app.post("/ingest/batch", status_code=201, dependencies=[Depends(require_token)])
def ingest_batch(body: list[RecordingIn], db: Session = Depends(get_db)):
    if len(body) > 1000:
        raise HTTPException(413, "Max 1000 recordings per batch")
    for r in body:
        _store(db, r)
    db.commit()
    return {"ok": True, "count": len(body)}


@app.get("/sessions", dependencies=[Depends(require_token)])
def sessions(db: Session = Depends(get_db)):
    rows = db.execute(select(Recording.session, func.count(), func.max(Recording.created_at))
                      .group_by(Recording.session)).all()
    return [{"session": s, "recordings": n, "last_recorded": t} for s, n, t in rows]


@app.post("/replays", status_code=202, dependencies=[Depends(require_token)])
def create_replay(body: ReplayIn, db: Session = Depends(get_db)):
    if not db.scalar(select(func.count()).select_from(Recording).where(Recording.session == body.session)):
        raise HTTPException(404, f"No recordings in session '{body.session}'")
    rp = Replay(session=body.session, target_url=body.target_url.rstrip("/"), ignore_paths=body.ignore_paths)
    db.add(rp)
    db.commit()
    replay_task.delay(rp.id, body.extra_headers)
    return {"id": rp.id, "status": rp.status}


def _get_replay(db, replay_id) -> Replay:
    rp = db.get(Replay, replay_id)
    if not rp:
        raise HTTPException(404, "Replay not found")
    return rp


@app.get("/replays/{replay_id}", dependencies=[Depends(require_token)])
def get_replay(replay_id: int, db: Session = Depends(get_db)):
    db.expire_all()
    rp = _get_replay(db, replay_id)
    return {k: getattr(rp, k) for k in ("id", "session", "target_url", "status", "error", "total", "breaking",
                                        "suspicious", "safe", "duration_s", "summary", "summary_mode")}


def _rows(db, replay_id, verdict=None):
    stmt = (select(ReplayResult, Recording).join(Recording, Recording.id == ReplayResult.recording_id)
            .where(ReplayResult.replay_id == replay_id).order_by(ReplayResult.id))
    if verdict:
        stmt = stmt.where(ReplayResult.verdict == verdict)
    return [{"method": rec.method, "path": rec.path, "old_status": rec.status, "new_status": res.new_status,
             "old_latency_ms": rec.latency_ms, "new_latency_ms": res.new_latency_ms,
             "verdict": res.verdict, "changes": res.changes} for res, rec in db.execute(stmt).all()]


@app.get("/replays/{replay_id}/results", dependencies=[Depends(require_token)])
def results(replay_id: int, verdict: str | None = None, db: Session = Depends(get_db)):
    _get_replay(db, replay_id)
    return _rows(db, replay_id, verdict)


@app.get("/replays/{replay_id}/report.html", response_class=HTMLResponse)
def report(replay_id: int, token: str = "", db: Session = Depends(get_db)):
    require_token(token)  # query param so the report can be opened in a browser
    rp = _get_replay(db, replay_id)
    return render_html(rp, _rows(db, replay_id))
