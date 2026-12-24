"""The shapes of the structured answers the model must give (Pydantic models).

When we hand one of these to the API, the model is forced to reply as JSON that matches it,
so we never have to parse free text for these steps.
"""
from typing import Literal

from pydantic import BaseModel, Field

Service = Literal["api-gateway", "order-service", "payment-service", "inventory-service"]
FaultType = Literal["latency", "errors", "memory_leak", "pool_exhaustion"]


class Suspect(BaseModel):
    service: Service
    reason: str = Field(description="One short factual reason with a number from the overview")


class TriageReport(BaseModel):
    suspects: list[Suspect] = Field(description="1 to 3 services, most suspicious first")
    symptoms: list[str] = Field(description="2 to 5 short factual observations from the overview")


class Conclusion(BaseModel):
    root_cause_service: Service
    fault_type: FaultType
    confidence: Literal["low", "medium", "high"]
    evidence: list[str] = Field(description="3 to 5 short facts with numbers, taken from the reports")