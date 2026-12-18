import os
import fault
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator
from tracing import setup_tracing

ORDER_URL = os.getenv("ORDER_URL", "http://localhost:8001")
TIMEOUT_SECONDS = float(os.getenv("DOWNSTREAM_TIMEOUT_SECONDS", "3.0"))

app = FastAPI(title="api-gateway")
app.include_router(fault.router)
fault.install(app)
Instrumentator(excluded_handlers=["/health", "/metrics", "/admin/.*"]).instrument(app).expose(app)
setup_tracing(app, "api-gateway")


class CheckoutRequest(BaseModel):
    item_id: int
    quantity: int = Field(default=1, gt=0)
    amount: float = Field(gt=0)


class CheckoutResponse(BaseModel):
    order_id: int
    status: str
    item_id: int
    quantity: int
    amount: float


@app.get("/health")
async def health():
    return {"status": "ok", "service": "api-gateway"}


@app.post("/checkout", response_model=CheckoutResponse)
async def checkout(request: CheckoutRequest):
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(f"{ORDER_URL}/order", json=request.model_dump())
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="order-service timed out")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="order-service is unreachable")

    if response.status_code != 200:
        try:
            detail = response.json().get("detail", "order-service error")
        except ValueError:
            detail = "order-service error"
        raise HTTPException(status_code=response.status_code, detail=detail)

    return response.json()