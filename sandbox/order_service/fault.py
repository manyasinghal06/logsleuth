from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/admin", tags=["admin"])


class FaultConfig(BaseModel):
    fault_type: Literal[
        "none", "latency", "errors", "memory_leak", "pool_exhaustion"
    ] = "none"
    latency_ms: int = Field(default=0, ge=0, le=10000)
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)


# The fault currently active in this service. Held in memory,
# so restarting the service also clears it.
store = {"config": FaultConfig()}


def get_current_fault() -> FaultConfig:
    return store["config"]


@router.get("/fault", response_model=FaultConfig)
async def read_fault():
    return get_current_fault()


@router.post("/fault", response_model=FaultConfig)
async def set_fault(config: FaultConfig):
    store["config"] = config
    return config


@router.delete("/fault", response_model=FaultConfig)
async def clear_fault():
    store["config"] = FaultConfig()
    return store["config"]