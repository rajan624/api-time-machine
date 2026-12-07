"""End-to-end demo without Docker/Redis: starts the collector, shop v1 (recorded) and
shop v2 as real HTTP servers, sends traffic to v1, replays it on v2, prints the report.

    python -m demo.run_demo            # from the repo root
"""
import os
import subprocess
import sys
import tempfile
import time

import httpx

from demo.traffic import generate
from timemachine.cli import main as cli

TOKEN = "demo-token"
PORTS = {"collector": 9000, "v1": 8001, "v2": 8002}


def _wait(url):
    for _ in range(100):
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"{url} did not start")


def main(n: int = 200) -> int:
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp}/tm.db", "CELERY_EAGER": "true",
           "INGEST_TOKEN": TOKEN, "TM_COLLECTOR": f"http://127.0.0.1:{PORTS['collector']}",
           "TM_TOKEN": TOKEN, "TM_SESSION": "demo"}
    uv = [sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port"]
    procs = [
        subprocess.Popen(uv + [str(PORTS["collector"]), "timemachine.main:app"], env=env),
        subprocess.Popen(uv + [str(PORTS["v1"]), "--factory", "demo.shop:recorded_v1"], env=env),
        subprocess.Popen(uv + [str(PORTS["v2"]), "--factory", "demo.shop:plain_v2"], env=env),
    ]
    try:
        for name, port in PORTS.items():
            _wait(f"http://127.0.0.1:{port}/health")
        t0 = time.perf_counter()
        generate(f"http://127.0.0.1:{PORTS['v1']}", n)
        print(f"Sent {n} requests to v1 in {time.perf_counter() - t0:.2f}s")
        time.sleep(1)  # let the recorder finish shipping
        return cli(["--server", env["TM_COLLECTOR"], "--token", TOKEN, "--session", "demo",
                    "--target", f"http://127.0.0.1:{PORTS['v2']}", "--ignore", "$.created_at"])
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 200))
