from celery import Celery

from timemachine.config import get_settings

s = get_settings()
celery = Celery("timemachine", broker=s.redis_url, backend=s.redis_url, include=["timemachine.tasks"])
celery.conf.task_always_eager = s.celery_eager
