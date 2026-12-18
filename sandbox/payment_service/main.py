import asyncio
import random
import fault
from fastapi import FastAPI
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator
from tracing import setup_tracing

app = FastAPI(title="payment-service")
app.include_router(fault.router)
fault.install(app)
Instrumentator(excluded_handlers=["/health", "/metrics", "/admin/.*"]).instrument(app).expose(app)
setup_tracing(app, "payment-service")
class PaymentRequest(BaseModel):
    order_id: int
    amount: float = Field(gt=0)


class PaymentResponse(BaseModel):
    order_id: int
    status: str
    amount: float


@app.get("/health")
async def health():
    return {"status": "ok", "service": "payment-service"}


@app.post("/pay", response_model=PaymentResponse)
async def pay(request: PaymentRequest):
    # Pretend to talk to a payment provider: takes 50-150 ms
    await asyncio.sleep(random.uniform(0.05, 0.15))
    return PaymentResponse(
        order_id=request.order_id,
        status="success",
        amount=request.amount,
    )