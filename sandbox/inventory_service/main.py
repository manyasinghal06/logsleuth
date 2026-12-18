import asyncio
import os
from contextlib import asynccontextmanager
import fault
import asyncpg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from prometheus_fastapi_instrumentator import Instrumentator
from tracing import setup_tracing

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://logsleuth:logsleuth@localhost:5432/shop"
)
POOL_MAX_SIZE = int(os.getenv("POOL_MAX_SIZE", "5"))
POOL_ACQUIRE_TIMEOUT = float(os.getenv("POOL_ACQUIRE_TIMEOUT_SECONDS", "0.5"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once at startup: open the connection pool
    app.state.pool = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=POOL_MAX_SIZE
    )
    yield
    # Runs once at shutdown: close it
    await app.state.pool.close()


app = FastAPI(title="inventory-service", lifespan=lifespan)
app.include_router(fault.router)
fault.install(app)
Instrumentator(excluded_handlers=["/health", "/metrics", "/admin/.*"]).instrument(app).expose(app)
setup_tracing(app, "inventory-service")


class StockItem(BaseModel):
    item_id: int
    name: str
    quantity: int


@app.get("/health")
async def health():
    return {"status": "ok", "service": "inventory-service"}


@app.get("/stock/{item_id}", response_model=StockItem)
async def get_stock(item_id: int):
    try:
        async with app.state.pool.acquire(timeout=POOL_ACQUIRE_TIMEOUT) as conn:
            row = await conn.fetchrow(
                "SELECT item_id, name, quantity FROM inventory WHERE item_id = $1",
                item_id,
            )
    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=503, detail="Database connection pool exhausted"
        )
    except (asyncpg.PostgresError, OSError):
        raise HTTPException(status_code=503, detail="Database unavailable")

    if row is None:
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    return StockItem(**dict(row))