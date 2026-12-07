from timemachine.celery_app import celery
from timemachine.db import SessionLocal
from timemachine.replay import run_replay


@celery.task
def replay_task(replay_id: int, extra_headers: dict | None = None):
    db = SessionLocal()
    try:
        return run_replay(db, replay_id, extra_headers).status
    finally:
        db.close()
