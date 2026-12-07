"""Sends a realistic mix of requests to the (recorded) v1 API."""
import random
import sys

import httpx


def generate(base_url: str, n: int = 200, seed: int = 7) -> int:
    rnd = random.Random(seed)
    with httpx.Client(base_url=base_url, timeout=10) as c:
        for _ in range(n):
            x = rnd.random()
            if x < 0.45:
                c.get(f"/products/{rnd.randint(1, 22)}")  # 21, 22 -> 404s (same in both versions)
            elif x < 0.70:
                c.get("/products", params={"category": rnd.choice(["books", "toys"])})
            elif x < 0.85:
                c.post("/orders", json={"product_id": rnd.randint(1, 20), "qty": rnd.randint(1, 3)})
            else:
                c.get("/cart")
    return n


if __name__ == "__main__":
    print(generate(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 200))
