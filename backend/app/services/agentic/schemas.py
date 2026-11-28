"""Contracts for model output. A response that does not fit is rejected and the offline provider is used instead."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")


class FieldRead(_Strict):
    value: str = Field(max_length=120)
    quote: str = Field(default="", max_length=240)


class DocRead(_Strict):
    document_matches_type: bool = True
    fields: dict[str, FieldRead] = Field(default_factory=dict)
    confidence: float = Field(default=0.0, ge=0, le=1)


class Inconsistency(_Strict):
    code: str = Field(max_length=40)
    text: str = Field(max_length=320)
    evidence: list[str] = Field(default_factory=list, max_length=5)


class MissingItem(_Strict):
    text: str = Field(max_length=260)
    audience: Literal["customer", "internal"] = "internal"


class ProposedAction(_Strict):
    action: str = Field(max_length=60)
    params: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(default="", max_length=400)


class Reasoning(_Strict):
    summary: str = Field(max_length=600)
    inconsistencies: list[Inconsistency] = Field(default_factory=list, max_length=10)
    missing_information: list[MissingItem] = Field(default_factory=list, max_length=10)
    actions: list[ProposedAction] = Field(default_factory=list, max_length=10)
    explanation: str = Field(default="", max_length=1200)
    confidence: float = Field(default=0.5, ge=0, le=1)
