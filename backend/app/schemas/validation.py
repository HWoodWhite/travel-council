"""Verified facts supplied by A/B, never accepted from the manual-edit client."""
from typing import Annotated

from pydantic import BaseModel, Field


class PlaceFacts(BaseModel):
    # YYYY-MM-DD -> [[HH:mm, HH:mm], ...]; [] means closed that day.
    opening_hours: dict[str, list[tuple[str, str]]] = Field(default_factory=dict)


class LegFacts(BaseModel):
    duration_minutes: int = Field(ge=0)
    walking_minutes: int = Field(default=0, ge=0)
    max_continuous_walking_minutes: int | None = Field(default=None, ge=0)


def walking_limit_exceeded(longest: int | None, total: int | None, limit: int) -> bool | None:
    """Return None when an older estimate has no evidence about continuous walking."""
    if longest is not None:
        return longest > limit
    # A total within the cap proves that each part of the route fits as well.
    if total is not None and total <= limit:
        return False
    return None


class ValidationFacts(BaseModel):
    places: dict[str, PlaceFacts] = Field(default_factory=dict)
    node_opening_notes: dict[str, str] = Field(default_factory=dict)
    legs: dict[str, LegFacts] = Field(default_factory=dict)
    node_walking_minutes: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    node_ticket_cny: dict[str, Annotated[float, Field(ge=0, allow_inf_nan=False)]] = Field(default_factory=dict)
