import os

os.environ.update(DATABASE_URL="sqlite://", CELERY_EAGER="true", INGEST_TOKEN="t0k", GEMINI_API_KEY="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from timemachine.db import Base, engine  # noqa: E402
from timemachine.main import app  # noqa: E402

H = {"X-API-Token": "t0k"}


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c
