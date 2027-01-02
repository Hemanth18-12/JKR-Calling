"""Public, owner-approved business facts stored on a single agent version."""
from __future__ import annotations

from datetime import date
import re
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jkr_db.business_evidence import contains_example
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^(?:\+?[0-9][0-9 ()-]{5,21}[0-9])?$")]


def _https_url(value: str):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.netloc.lower() != url.hostname
            or re.search(r"[\s\\\x00-\x1f]", value)):
        raise ValueError("Use an HTTPS link without credentials or custom ports")
    return url


class Branch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Name
    address: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    building: Short = ""
    street: Short = ""
    area: Short = ""
    city: Short = ""
    state: Short = ""
    postal_code: Short = ""
    landmark: Short = ""
    access: Text = ""
    phone: Phone = ""
    hours: Text = ""
    services: Text = ""
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    maps_url: Text = ""

    @field_validator("maps_url")
    @classmethod
    def google_maps_link(cls, value: str) -> str:
        if value:
            url = _https_url(value)
            if not (
                (url.hostname == "maps.app.goo.gl" and re.fullmatch(r"/[A-Za-z0-9_-]+/?", url.path))
                or (url.hostname in ("www.google.com", "google.com") and
                    (url.path == "/maps" or url.path.startswith("/maps/")))
                or (url.hostname == "maps.google.com" and url.path in ("", "/", "/maps"))
            ):
                raise ValueError("Paste a Google Maps share link")
        return value

    @model_validator(mode="after")
    def coordinate_pair(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Supply both coordinates or leave both empty")
        return self


class BusinessProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: Name
    business_type: Literal["physical", "clinic", "online", "home", "multiple", "hybrid", "custom"]
    timezone: Name
    description: Text = ""
    hours: Text = ""
    channels: Short = ""
    phone: Phone = ""
    email: Short = ""
    website: Text = ""
    services: Text = ""
    prices: Text = ""
    offer: Text = ""
    offer_expires: str = ""
    facts: dict[Name, Text] = Field(default_factory=dict, max_length=24)
    branches: list[Branch] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_profile(self) -> Self:
        if contains_example(self.model_dump()):
            raise ValueError("Remove example details or replace them with verified business information")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Choose a valid timezone") from error
        if self.website:
            _https_url(self.website)
        if self.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", self.email):
            raise ValueError("Check the business email")
        if bool(self.offer) != bool(self.offer_expires):
            raise ValueError("Provide the offer and its last valid date together")
        if self.offer_expires and date.fromisoformat(self.offer_expires).isoformat() != self.offer_expires:
            raise ValueError("Use YYYY-MM-DD for the offer expiry date")
        if self.business_type == "online" and self.branches:
            raise ValueError("Online-only businesses cannot publish branch addresses")
        if len({b.name.casefold() for b in self.branches}) != len(self.branches):
            raise ValueError("Give each branch a distinct name")
        return self
