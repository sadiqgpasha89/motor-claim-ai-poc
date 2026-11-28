from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Severity = Literal["minor", "moderate", "severe"]
LossType = Literal["collision", "overturning", "fire", "flood", "theft", "vandalism", "natural_calamity", "wear_and_tear"]


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class DamagedComponent(BaseModel):
    component: str = Field(min_length=2, max_length=40)
    severity: Severity


class InfoResponseIn(BaseModel):
    answer: str = Field(min_length=3, max_length=2000)


class ClaimIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    policy_id: str
    loss_type: LossType
    incident_at: datetime
    location: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    driver_name: str = Field(default="", max_length=120)
    licence_valid: bool = True
    alcohol_involved: bool = False
    injury: bool = False
    third_party_involved: bool = False
    airbags_deployed: bool = False
    fir_number: str = Field(default="", max_length=60)
    damaged_components: list[DamagedComponent] = Field(default_factory=list, max_length=20)
    garage_id: str | None = None
    preferred_language: Literal["en", "hi"] = "en"

    @field_validator("damaged_components")
    @classmethod
    def _unique(cls, v: list[DamagedComponent]) -> list[DamagedComponent]:
        keys = [d.component for d in v]
        if len(keys) != len(set(keys)):
            raise ValueError("Each component can be listed once")
        return v


class EstimateLineIn(BaseModel):
    component: str = Field(min_length=2, max_length=40)
    line_type: Literal["part", "labour", "paint", "consumable"]
    description: str = Field(default="", max_length=200)
    amount: Decimal = Field(ge=0, le=Decimal("10000000"), decimal_places=2)


class EstimateIn(BaseModel):
    lines: list[EstimateLineIn] = Field(min_length=1, max_length=80)


class TaskResolveIn(BaseModel):
    outcome: str = Field(min_length=3, max_length=30)
    notes: str = Field(default="", max_length=2000)
    severity_overrides: dict[str, Severity] = Field(default_factory=dict)


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected", "send_back"]
    rationale: str = Field(default="", max_length=2000)


class AdjustIn(BaseModel):
    adjustment_inr: Decimal = Field(decimal_places=2)
    reason: str = Field(min_length=10, max_length=500)
