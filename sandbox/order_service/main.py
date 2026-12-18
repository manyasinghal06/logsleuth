import itertools
import os
import fault
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator
from tracing import setup_tracing

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8003")
PAYMENT_URL = os.getenv("PAYMENT_URL", "http://localhost:8002")
TIMEOUT_SECONDS = float(os.getenv("DOWNSTREAM_TIMEOUT_SECONDS", "1.0"))

app = FastAPI(title="order-service")
app.include_router(fault.router)
fault.install(app)
Instrumentator(excluded_handlers=["/health", "/metrics", "/admin/.*"]).instrument(app).expose(app)
setup_tracing(app, "order-service")
order_ids = itertools.count(1)


class OrderRequest(BaseModel):
    item_id: int
    quantity: int = Field(default=1, gt=0)
    amount: float = Field(gt=0)


class OrderResponse(BaseModel):
    order_id: int
    status: str
    item_id: int
    quantity: int
    amount: float


async def call_service(method: str, url: str, name: str, **kwargs):
    """Call another service. Turn network problems into clear HTTP errors."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            return await client.request(method, url, **kwargs)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail=f"{name} timed out")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail=f"{name} is unreachable")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "order-service"}


@app.post("/order", response_model=OrderResponse)
async def create_order(order: OrderRequest):
    # Step 1: check stock
    stock_response = await call_service(
        "GET", f"{INVENTORY_URL}/stock/{order.item_id}", "inventory-service"
    )
    if stock_response.status_code == 404:
        raise HTTPException(status_code=404, detail=f"Item {order.item_id} not found")
    if stock_response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"inventory-service returned {stock_response.status_code}",
        )
    if stock_response.json()["quantity"] < order.quantity:
        raise HTTPException(status_code=409, detail="Not enough stock")

    # Step 2: take payment
    order_id = next(order_ids)
    payment_response = await call_service(
        "POST",
        f"{PAYMENT_URL}/pay",
        "payment-service",
        json={"order_id": order_id, "amount": order.amount},
    )
    if payment_response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"payment-service returned {payment_response.status_code}",
        )

    return OrderResponse(
        order_id=order_id,
        status="confirmed",
        item_id=order.item_id,
        quantity=order.quantity,
        amount=order.amount,
    )