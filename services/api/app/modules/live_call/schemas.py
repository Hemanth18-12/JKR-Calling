from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class LiveTestCallCreate(BaseModel):
    agent_id: uuid.UUID
    to_number: str | None = Field(default=None, min_length=6, max_length=40)
    destination_id: uuid.UUID | None = None
    customer_name: str | None = Field(default=None, max_length=100)


class LiveTestCallStarted(BaseModel):
    call_id: uuid.UUID
    call_sid: str
    status: str
