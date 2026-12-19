import asyncio
import logging
import random
from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger("fault")

# Never inject faults into housekeeping endpoints, or healthchecks and resets would break
SKIP_PREFIXES = ("/health", "/metrics", "/admin")


class FaultConfig(BaseModel):
    fault_type: Literal["none", "latency", "errors", "memory_leak", "pool_exhaustion"] = "none"
    latency_ms: int = Field(default=0, ge=0, le=10000)
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    leak_kb: int = Field(default=128, ge=1, le=4096)  # memory leaked per request


store = {"config": FaultConfig()}

# Everything appended here is never freed: that is the "leak"
_leaked: list[bytes] = []


def get_current_fault() -> FaultConfig:
    return store["config"]


@router.get("/fault")
async def read_fault() -> FaultConfig:
    return store["config"]


@router.post("/fault")
async def set_fault(config: FaultConfig) -> FaultConfig:
    store["config"] = config
    if config.fault_type != "memory_leak":
        _leaked.clear()
    logger.warning(
        "FAULT SET type=%s latency_ms=%s error_rate=%s leak_kb=%s",
        config.fault_type,
        config.latency_ms,
        config.error_rate,
        config.leak_kb,
    )
    return config


@router.delete("/fault")
async def clear_fault() -> FaultConfig:
    store["config"] = FaultConfig()
    _leaked.clear()
    logger.warning("FAULT CLEARED")
    return store["config"]


def install(app: FastAPI) -> None:
    """Make the stored fault actually do something."""

    @app.middleware("http")
    async def apply_fault(request: Request, call_next):
        if request.url.path.startswith(SKIP_PREFIXES):
            return await call_next(request)

        cfg = store["config"]

        if cfg.fault_type == "latency" and cfg.latency_ms > 0:
            await asyncio.sleep(cfg.latency_ms / 1000)

        elif cfg.fault_type == "errors" and random.random() < cfg.error_rate:
            return JSONResponse(
                status_code=500,
                content={"detail": "Injected fault: random internal error"},
            )

        elif cfg.fault_type == "memory_leak":
            # Real bytes (not lazy zeros), kept forever
            _leaked.append(b"x" * (cfg.leak_kb * 1024))

        # pool_exhaustion is added in block 3C
        return await call_next(request)