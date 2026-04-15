import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

LOCATION_PATTERN = re.compile(r"^[A-Za-z0-9 .,'&()-]+$")

ModeType = Literal["balanced", "fastest", "safest"]
TravelTimeType = Literal["morning_peak", "afternoon", "evening_rush", "night"]
UserType = Literal["student", "office_commuter", "solo_traveler"]


def normalize_user_text(value: str) -> str:
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        raise ValueError("Value cannot be blank")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("Control characters are not allowed")
    if len(cleaned) > 100:
        raise ValueError("Value is too long")
    return cleaned


class RouteRequest(BaseModel):
    origin: str = Field(..., min_length=1, max_length=100)
    destination: str = Field(..., min_length=1, max_length=100)
    mode: ModeType
    travel_time: TravelTimeType = "afternoon"
    user_type: UserType = "solo_traveler"

    @field_validator("origin", "destination")
    @classmethod
    def validate_location(cls, value: str) -> str:
        cleaned = normalize_user_text(value)
        if not LOCATION_PATTERN.fullmatch(cleaned):
            raise ValueError("Location contains unsupported characters")
        return cleaned

    @model_validator(mode="after")
    def validate_distinct_locations(self):
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("Origin and destination must be different")
        return self


class AlertItem(BaseModel):
    location: str
    message: str
    severity: Literal["low", "medium", "high"]


class SegmentBreakdown(BaseModel):
    start: str
    end: str
    distance_km: float
    congestion: float
    safety: float
    score: float


class ComparisonItem(BaseModel):
    mode: ModeType
    eta_minutes: int
    total_distance_km: float
    route_score: float
    path: list[str]


class RouteResponse(BaseModel):
    origin: str
    destination: str
    mode: ModeType
    travel_time: TravelTimeType
    user_type: UserType
    eta_minutes: int
    total_distance_km: float
    route_score: float
    path: list[str]
    segments: list[SegmentBreakdown]
    alerts: list[AlertItem]
    cache_hit: bool
    explanation: list[str]
    comparisons: list[ComparisonItem]