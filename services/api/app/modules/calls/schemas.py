from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class TestCallCreate(BaseModel):
    agent_id: uuid.UUID
    contact_name: str | None = None
    contact_id: uuid.UUID | None = None
    phone_e164: str | None = None


class TurnInfo(BaseModel):
    turn_ref: str
    text: str


class TestCallStarted(BaseModel):
    call_id: uuid.UUID
    status: str
    language: str
    greeting: str
    conversation_state: dict


class UserTurnCreate(BaseModel):
    text: str


class UserTurnResponse(BaseModel):
    user_turn: TurnInfo
    interruption_classification: str
    stop_latency_ms: int | None
    agent_turn: TurnInfo | None
    conversation_state: dict
    call_status: str


class EndCallResponse(BaseModel):
    call_id: uuid.UUID
    status: str
    outcome_category: str
    lead_score: str


class CallTurnOut(BaseModel):
    turn_ref: str
    sequence_index: int
    speaker: str
    text: str
    language: str | None
    confidence: float | None
    is_interrupted: bool
    started_at: datetime


class VoiceTiming(BaseModel):
    turn: str
    stages: dict[str, list[int]]
    config: dict[str, str]


class CallLatencyMetricOut(BaseModel):
    provider: str | None = None
    stage: str
    duration_ms: int
    is_simulated: bool
    recorded_at: datetime


class InterruptionEventOut(BaseModel):
    classification: str
    stop_latency_ms: int | None
    occurred_at: datetime


class CallOutcomeOut(BaseModel):
    category: str
    lead_score: str | None
    score_reasons: list[str]
    objective_status: str | None
    notes: str | None


class CallListItem(BaseModel):
    call_id: uuid.UUID
    status: str
    direction: str
    contact_name: str | None
    outcome_category: str | None
    started_at: datetime | None
    duration_seconds: int | None
    is_mock: bool
    campaign_id: uuid.UUID | None = None


class AudioInputDiagnosticOut(BaseModel):
    status: str
    language_code: str | None = None
    provider_http_status: int | None = None
    failure_type: str | None = None
    recorded_at: datetime


class CallDetail(BaseModel):
    call_id: uuid.UUID
    status: str
    direction: str
    language: str | None
    agent_id: uuid.UUID
    started_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    conversation_state: dict
    turns: list[CallTurnOut]
    interruptions: list[InterruptionEventOut]
    latency_metrics: list[CallLatencyMetricOut]
    voice_timings: list[VoiceTiming] = []
    outcome: CallOutcomeOut | None
    is_mock: bool = False
    end_reason: str | None = None
    audio_input_diagnostics: list[AudioInputDiagnosticOut] = Field(default_factory=list)
    recording_url: str | None = None
    transcript_url: str | None = None


class WhisperCreate(BaseModel):
    text: str
    supervisor_name: str = "Supervisor"


class BargeCreate(BaseModel):
    action: str = "takeover"
    supervisor_name: str = "Supervisor"


class ListenCreate(BaseModel):
    supervisor_id: str = "supervisor"


class TerminateCreate(BaseModel):
    reason: str = "supervisor_terminated"


class SupervisorActionOut(BaseModel):
    call_id: str
    status: str
    action: str | None = None
    detail: dict | None = None
