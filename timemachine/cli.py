"""CI helper: start a replay, wait, print the summary, exit 1 on breaking changes.

python -m timemachine.cli --server http://tm:9000 --token $TM_TOKEN \
    --session prod-2026-12-08 --target http://localhost:8001 --ignore '$.created_at'
"""
import argparse
import sys
import time

import httpx


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="timemachine")
    p.add_argument("--server", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--ignore", action="append", default=[])
    p.add_argument("--header", action="append", default=[], help="Name: value, added to replayed requests")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--allow-breaking", action="store_true")
    a = p.parse_args(argv)
    extra = dict(h.split(":", 1) for h in a.header)
    extra = {k.strip(): v.strip() for k, v in extra.items()}
    h = {"X-API-Token": a.token}
    with httpx.Client(base_url=a.server, headers=h, timeout=30) as c:
        r = c.post("/replays", json={"session": a.session, "target_url": a.target,
                                     "ignore_paths": a.ignore, "extra_headers": extra})
        r.raise_for_status()
        rid = r.json()["id"]
        deadline = time.time() + a.timeout
        while True:
            rp = c.get(f"/replays/{rid}").json()
            if rp["status"] in ("done", "failed") or time.time() > deadline:
                break
            time.sleep(2)
    if rp["status"] != "done":
        print(f"Replay {rid} did not finish: {rp['status']} {rp.get('error') or ''}")
        return 2
    print(f"Replay {rid}: {rp['total']} requests | {rp['breaking']} breaking | "
          f"{rp['suspicious']} suspicious | {rp['safe']} safe\n")
    print(rp["summary"])
    print(f"\nFull report: {a.server}/replays/{rid}/report.html?token=<token>")
    return 1 if rp["breaking"] and not a.allow_breaking else 0


if __name__ == "__main__":
    sys.exit(main())
