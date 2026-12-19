from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict

PROMPT_VERSION = "intake.3"

Intent = Literal[
    "order",
    "revision",
    "cancellation",
    "resend",
    "quote",
    "billing",
    "return",
    "complaint",
    "onboarding",
    "automatic_reply",
    "spam",
    "other",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Item(StrictModel):
    description: str
    explicit_sku: str | None
    quantity: float | None
    unit: Literal["case", "each", "box", "roll", "caja", "unspecified", "other"]
    requested_unit_price: float | None
    change: Literal["set", "add", "subtract"]
    evidence: str


class Request(StrictModel):
    intent: Intent
    destination: str | None
    customer_po: str | None
    order_number: str | None
    requested_date: str | None
    history_reference: Literal["none", "last", "usual", "earlier_today"]
    mentions_attachment: bool
    items: list[Item]
    evidence: str


class Interpretation(StrictModel):
    requests: list[Request]


@dataclass
class AgentResult:
    interpretation: Interpretation
    model: str
    calls: list[dict] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    prompt_version: str = PROMPT_VERSION

    def audit(self, email_id: str):
        return {
            "email_id": email_id,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "latency_ms": sum(call["latency_ms"] for call in self.calls),
            "usage": {
                name: sum(call[name] for call in self.calls)
                for name in ("prompt_tokens", "completion_tokens")
            },
            "calls": self.calls,
            "tools": self.tools,
        }
