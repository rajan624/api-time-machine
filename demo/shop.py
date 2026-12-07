"""A tiny demo "shop" API in two versions.

v2 contains INTENTIONAL changes, so we can check what the Time Machine catches:

  Breaking (5):
    B1  GET  /products/{id}  price: number -> string
    B2  GET  /products/{id}  in_stock removed (replaced by stock_status)
    B3  GET  /products       total: number -> string
    B4  POST /orders         order_id renamed to id
    B5  GET  /cart           now returns 410 Gone (moved)
  Safe (2):
    S1  GET  /products/{id}  new field rating
    S2  GET  /products       new field page
  Suspicious (2):
    U1  GET  /products/{id}  ~150 ms slower (simulated slow query)
    U2  GET  /products?category=books  discount value changed 10 -> 15
  Noise (should be ignored with --ignore '$.created_at'):
    POST /orders created_at is different on every call
"""
import os
import time
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

PRODUCTS = {
    i: {"id": i, "name": f"Product {i}", "category": "books" if i % 2 else "toys", "price": 100 + i * 10, "stock": i % 4}
    for i in range(1, 21)
}


class OrderIn(BaseModel):
    product_id: int
    qty: int = 1


def create_app(version: str) -> FastAPI:
    v2 = version == "v2"
    app = FastAPI(title=f"Demo Shop {version}")
    state = {"next_order": 1}

    @app.get("/health")
    def health():
        return {"ok": True, "version": version}

    @app.get("/products")
    def list_products(category: str | None = None):
        items = [p for p in PRODUCTS.values() if not category or p["category"] == category]
        out = {"items": [{"id": p["id"], "name": p["name"]} for p in items],
               "total": str(len(items)) if v2 else len(items)}                      # B3
        if category == "books":
            out["discount"] = 15 if v2 else 10                                     # U2
        if v2:
            out["page"] = 1                                                         # S2
        return out

    @app.get("/products/{pid}")
    def get_product(pid: int):
        p = PRODUCTS.get(pid)
        if not p:
            raise HTTPException(404, "not found")
        out = {"id": p["id"], "name": p["name"], "category": p["category"],
               "price": f"{p['price']:.2f}" if v2 else p["price"]}                  # B1
        if v2:
            out["stock_status"] = "in_stock" if p["stock"] else "out_of_stock"      # B2
            out["rating"] = 4.2                                                     # S1
            time.sleep(0.15)                                                        # U1
        else:
            out["in_stock"] = p["stock"] > 0
        return out

    @app.post("/orders", status_code=201)
    def create_order(o: OrderIn):
        if o.product_id not in PRODUCTS:
            raise HTTPException(404, "product not found")
        oid = state["next_order"]
        state["next_order"] += 1
        key = "id" if v2 else "order_id"                                            # B4
        return {key: oid, "product_id": o.product_id, "qty": o.qty,
                "total": PRODUCTS[o.product_id]["price"] * o.qty,
                "created_at": datetime.now(timezone.utc).isoformat()}

    @app.get("/cart")
    def cart(response: Response):
        if v2:
            response.status_code = 410                                              # B5
            return {"detail": "moved to /v2/cart"}
        return {"items": [], "count": 0}

    return app


def recorded_v1():
    """v1 with the recorder middleware attached (used by run_demo.py)."""
    from timemachine.recorder import RecorderMiddleware

    app = create_app("v1")
    app.add_middleware(RecorderMiddleware, collector_url=os.environ["TM_COLLECTOR"],
                       token=os.environ["TM_TOKEN"], session=os.environ.get("TM_SESSION", "demo"))
    return app


def plain_v2():
    return create_app("v2")
