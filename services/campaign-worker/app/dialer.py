"""The campaign dialer loop (docs/ARCHITECTURE.md §3, §1's "campaign-worker").

`run_dispatch_batch` is the only place a call is ever dispatched from a
campaign — it runs the shared `jkr_db.safety_gate.run_safety_gate` for each
candidate contact, and only after every check passes does it reserve the
contact (Redis lock + rate-limit increment + status flip) and dial.

Since this pass has no real telephony adapter wired into voice-worker at all
(services/voice-worker/app/conversation_engine.py hardcodes `is_mock=True`
and never touches `MockTelephony` — a carried-forward Phase 3 scope
boundary, not something introduced here), every dispatch this loop performs
is a mock call. What's real: the safety gate, the reserve/lock/rate-limit
mechanics, the retry scheduling and backoff, and — since a campaign call has
no human typing responses the way Test Lab's operator does — an
auto-play "mock customer" that answers the agent's questions with a small
round-robin set of generic replies so the call runs to a real completion
(real turns, real extraction, real post-call intelligence) without a human
in the loop. This is a deliberate simplification of "who plays the
customer," documented here and in docs/IMPLEMENTATION_CHECKLIST.md, not a
hidden shortcut.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import UTC, datetime, timedelta

import httpx
from jkr_db.models.agents import Agent
from jkr_db.models.campaigns import (
    Campaign,
    CampaignAttempt,
    CampaignContact,
    CampaignSchedule,
    RetryJob,
)
from jkr_db.models.contacts import Contact
from jkr_db.models.tenancy import Workspace
from jkr_db.safety_gate import RATE_LIMIT_MAX_PER_WINDOW, dispatch_lock_key, rate_limit_key, run_safety_gate, within_calling_hours
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings

BATCH_SIZE = 1  # release the campaign lock after each attempt so pause/cancel can intervene
MAX_CUSTOMER_TURNS = 6
RESERVE_LOCK_TTL_SECONDS = 300
RATE_LIMIT_WINDOW_SECONDS = 60
DEFAULT_BACKOFF_MINUTES = [30, 120, 480]
SELF_RESCHEDULE_MIN_DELAY_S = 5
SELF_RESCHEDULE_MAX_DELAY_S = 300
# Waiting out each agent turn's `estimated_duration_ms` (plus this margin)
# before replying isn't cosmetic pacing — TurnManager classifies any reply
# arriving before that window elapses (or under `min_interruption_ms`) as a
# false-positive filler and never advances conversation state (see
# services/voice-worker/app/turn_manager.py). A reply-immediately loop here
# would make every campaign call end up "unreachable" with empty
# extracted_summary despite the HTTP calls all succeeding — that exact bug
# was caught live before this margin was added; see
# docs/IMPLEMENTATION_CHECKLIST.md Phase 5.
REPLY_DELAY_MARGIN_MS = 150

# Deliberately generic — conversation_engine.submit_user_turn stores whatever
# text arrives as the answer to the field currently being asked about, so
# these don't need to be field-specific to genuinely advance the script (see
# module docstring above).
CANNED_CUSTOMER_REPLIES = [
    "Yes, that works for me.",
    "Sure, tell me more about that.",
    "Okay, that sounds fine.",
    "Yes please, go ahead.",
    "That's right.",
    "Sounds good to me.",
]


def pick_customer_reply(turn_index: int) -> str:
    return CANNED_CUSTOMER_REPLIES[turn_index % len(CANNED_CUSTOMER_REPLIES)]


def should_stop_conversation(conversation_state: dict) -> bool:
    return conversation_state.get("next_best_action") == "close_conversation"


def simulate_connect_outcome(contact_id: uuid.UUID, attempt_number: int) -> str:
    """Deterministic (not truly random, so reproducible in tests and demos)
    stand-in for "did the phone actually get answered" — biased heavily
    toward `answered` since this is a demo, not a churn simulator."""
    digest = hashlib.sha256(f"{contact_id}:{attempt_number}".encode()).digest()
    roll = digest[0] % 100
    if roll < 80:
        return "answered"
    if roll < 90:
        return "no_answer"
    if roll < 96:
        return "busy"
    return "provider_error"


def retry_reason_for_outcome(outcome: str) -> str:
    return {"no_answer": "no_answer", "busy": "busy", "provider_error": "provider_error"}.get(outcome, "provider_error")


def next_retry_delay_minutes(attempt_number: int, backoff_minutes: list[int]) -> int:
    if not backoff_minutes:
        backoff_minutes = DEFAULT_BACKOFF_MINUTES
    index = min(max(attempt_number - 1, 0), len(backoff_minutes) - 1)
    return backoff_minutes[index]


def calculate_adaptive_retry_time(
    attempt_number: int,
    now: datetime,
    reason: str,
    backoff: list[int] | None = None,
) -> datetime:
    """Calculates adaptive retry timing for no-answer/busy contacts.
    Instead of simply waiting fixed minutes, contacts that didn't answer in a given
    time bucket (e.g. Morning 10-13 IST) are shifted to an alternate time bucket
    (Afternoon 14-16:30 IST or Evening 16:30-18:30 IST), significantly increasing
    contact pick-up rates.
    """
    delay_minutes = next_retry_delay_minutes(attempt_number, backoff or DEFAULT_BACKOFF_MINUTES)
    base_scheduled = now + timedelta(minutes=delay_minutes)

    if reason not in ("no_answer", "busy"):
        return base_scheduled

    # Calculate IST hour (UTC + 5:30)
    ist_offset = timedelta(hours=5, minutes=30)
    ist_now = now + ist_offset
    hour = ist_now.hour

    # Adaptive bucket heuristic:
    # Bucket 1: Morning (<13:00 IST) -> Shift to Afternoon bucket (14:30 IST)
    # Bucket 2: Afternoon (13:00 to 16:30 IST) -> Shift to Evening bucket (17:00 IST)
    # Bucket 3: Evening / Late (>=16:30 IST) -> Shift to Morning bucket next day (10:30 IST)
    if hour < 13:
        target_ist = ist_now.replace(hour=14, minute=30, second=0, microsecond=0)
        if target_ist <= ist_now:
            target_ist += timedelta(hours=2)
    elif hour < 16:
        target_ist = ist_now.replace(hour=17, minute=0, second=0, microsecond=0)
        if target_ist <= ist_now:
            target_ist += timedelta(hours=1, minutes=30)
    else:
        # Move to next business day morning
        tomorrow_ist = ist_now + timedelta(days=1)
        target_ist = tomorrow_ist.replace(hour=10, minute=30, second=0, microsecond=0)

    adaptive_scheduled = target_ist - ist_offset

    # Ensure the scheduled time is never earlier than the minimum backoff delay
    min_scheduled = now + timedelta(minutes=min(15, delay_minutes))
    if adaptive_scheduled < min_scheduled:
        adaptive_scheduled = base_scheduled

    return adaptive_scheduled


def clamp_seconds(seconds: float) -> int:
    return max(SELF_RESCHEDULE_MIN_DELAY_S, min(SELF_RESCHEDULE_MAX_DELAY_S, int(seconds)))


async def _run_mock_call(
    settings: Settings, *, workspace_id: uuid.UUID, campaign_id: uuid.UUID, contact_id: uuid.UUID,
    contact_name: str, agent_id: uuid.UUID,
) -> dict | None:
    headers = {"X-Internal-Token": settings.internal_service_token}
    async with httpx.AsyncClient(base_url=settings.voice_worker_base_url, timeout=15.0) as client:
        try:
            resp = await client.post(
                "/sessions",
                json={
                    "workspace_id": str(workspace_id), "agent_id": str(agent_id), "contact_name": contact_name,
                    "campaign_id": str(campaign_id), "contact_id": str(contact_id),
                },
                headers=headers,
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            return None

        session = resp.json()
        state = session.get("conversation_state") or {}
        # Campaigns currently have no paid-call reservation or settlement
        # contract. Refuse to advance any session without explicit mock proof.
        if state.get("is_mock") is not True:
            return None
        call_id = session["call_id"]
        pending_agent_duration_ms = session.get("estimated_duration_ms") or 0

        turn_index = 0
        while turn_index < MAX_CUSTOMER_TURNS and not should_stop_conversation(state):
            await asyncio.sleep((pending_agent_duration_ms + REPLY_DELAY_MARGIN_MS) / 1000)
            try:
                resp = await client.post(
                    f"/sessions/{call_id}/user-turn",
                    json={"workspace_id": str(workspace_id), "text": pick_customer_reply(turn_index)},
                    headers=headers,
                )
                resp.raise_for_status()
            except httpx.HTTPError:
                break
            payload = resp.json()
            state = payload["conversation_state"]
            agent_turn = payload.get("agent_turn") or {}
            pending_agent_duration_ms = agent_turn.get("estimated_duration_ms") or 0
            turn_index += 1

        try:
            resp = await client.post(
                f"/sessions/{call_id}/end",
                json={"workspace_id": str(workspace_id), "end_reason": "agent_ended"},
                headers=headers,
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            return None

        payload = resp.json()
        return {"call_id": uuid.UUID(call_id), "outcome_category": payload["outcome_category"], "lead_score": payload["lead_score"]}


async def _fetch_work_items(
    db: AsyncSession, *, workspace_id: uuid.UUID, campaign_id: uuid.UUID, now: datetime,
) -> list[tuple[CampaignContact, Contact, RetryJob | None]]:
    pending_result = await db.execute(
        select(CampaignContact, Contact)
        .join(Contact, Contact.id == CampaignContact.contact_id)
        .where(Contact.workspace_id == workspace_id, CampaignContact.workspace_id == workspace_id,
               CampaignContact.campaign_id == campaign_id, CampaignContact.status == "pending")
        .order_by(CampaignContact.created_at)
        .limit(BATCH_SIZE)
    )
    items: list[tuple[CampaignContact, Contact, RetryJob | None]] = [(cc, contact, None) for cc, contact in pending_result.all()]

    due_result = await db.execute(
        select(CampaignContact, Contact, RetryJob)
        .join(Contact, Contact.id == CampaignContact.contact_id)
        .join(RetryJob, RetryJob.campaign_contact_id == CampaignContact.id)
        .where(
            CampaignContact.workspace_id == workspace_id, CampaignContact.campaign_id == campaign_id,
            RetryJob.workspace_id == workspace_id, Contact.workspace_id == workspace_id,
            CampaignContact.status == "retry_scheduled", RetryJob.executed_at.is_(None), RetryJob.cancelled_at.is_(None),
            RetryJob.scheduled_for <= now,
        )
        .order_by(RetryJob.scheduled_for)
        .limit(BATCH_SIZE)
    )
    items.extend((cc, contact, retry_job) for cc, contact, retry_job in due_result.all())
    return items[:BATCH_SIZE]


async def _process_item(
    db: AsyncSession, redis_client, settings: Settings, *, campaign: Campaign, workspace: Workspace,
    schedule: CampaignSchedule | None, campaign_contact: CampaignContact, contact: Contact, retry_job: RetryJob | None,
) -> None:
    now = datetime.now(UTC)
    checks = await run_safety_gate(
        db, redis_client, campaign=campaign, campaign_contact=campaign_contact, contact=contact, workspace=workspace, schedule=schedule,
    )
    passed = all(c["passed"] for c in checks)
    attempt_number = campaign_contact.attempt_count + 1

    if not passed:
        failed_check = next(c["check"] for c in checks if not c["passed"])
        db.add(
            CampaignAttempt(
                workspace_id=workspace.id, campaign_contact_id=campaign_contact.id, attempt_number=attempt_number,
                gate_result={"checks": checks}, dispatched=False, outcome=None, failure_reason=f"gate:{failed_check}",
            )
        )
        # Permanent blocks must not starve later contacts. Temporary blocks
        # leave due retries available rather than marking them executed.
        if failed_check in {"consent", "phone_valid", "not_suppressed", "max_attempts"}:
            campaign_contact.status = "failed" if failed_check == "max_attempts" else "suppressed"
            if retry_job is not None:
                retry_job.cancelled_at = now
        await db.flush()
        return

    lock_key = dispatch_lock_key(campaign.id, contact.id)
    owner = uuid.uuid4().hex
    acquired = await redis_client.set(lock_key, owner, nx=True, ex=RESERVE_LOCK_TTL_SECONDS)
    if not acquired:
        return  # lost the race this cycle — try again next batch

    try:
        count = await redis_client.incr(rate_limit_key(workspace.id, now=now))
        await redis_client.expire(rate_limit_key(workspace.id, now=now), RATE_LIMIT_WINDOW_SECONDS)
        if count > RATE_LIMIT_MAX_PER_WINDOW:
            return
        if retry_job is not None:
            retry_job.executed_at = now

        campaign_contact.status = "dialing"
        campaign_contact.attempt_count = attempt_number
        campaign_contact.last_attempt_at = now
        await db.flush()

        connect_outcome = simulate_connect_outcome(contact.id, attempt_number)
        backoff = campaign.retry_policy.get("backoff_minutes", DEFAULT_BACKOFF_MINUTES) if campaign.retry_policy else DEFAULT_BACKOFF_MINUTES

        if connect_outcome != "answered":
            db.add(
                CampaignAttempt(
                    workspace_id=workspace.id, campaign_contact_id=campaign_contact.id, attempt_number=attempt_number,
                    gate_result={"checks": checks}, dispatched=True, outcome=connect_outcome,
                    failure_reason=f"simulated connect result: {connect_outcome}",
                )
            )
            _schedule_retry_or_fail(db, campaign=campaign, campaign_contact=campaign_contact, attempt_number=attempt_number, reason=retry_reason_for_outcome(connect_outcome), backoff=backoff, now=now)
            await db.flush()
            return

        contact.last_call_at = now
        campaign_contact.status = "in_progress"
        await db.flush()

        call_result = await _run_mock_call(
            settings, workspace_id=workspace.id, campaign_id=campaign.id, contact_id=contact.id,
            contact_name=contact.full_name, agent_id=campaign.agent_id,
        )

        if call_result is None:
            db.add(
                CampaignAttempt(
                    workspace_id=workspace.id, campaign_contact_id=campaign_contact.id, attempt_number=attempt_number,
                    gate_result={"checks": checks}, dispatched=True, outcome="provider_error",
                    failure_reason="voice-worker call failed or was unreachable",
                )
            )
            _schedule_retry_or_fail(db, campaign=campaign, campaign_contact=campaign_contact, attempt_number=attempt_number, reason="provider_error", backoff=backoff, now=now)
        else:
            db.add(
                CampaignAttempt(
                    workspace_id=workspace.id, campaign_contact_id=campaign_contact.id, attempt_number=attempt_number,
                    call_session_id=call_result["call_id"], gate_result={"checks": checks}, dispatched=True,
                    outcome=call_result["outcome_category"],
                )
            )
            campaign_contact.status = "completed"
            campaign_contact.extracted_summary = {"outcome_category": call_result["outcome_category"], "lead_score": call_result["lead_score"]}
        await db.flush()
    finally:
        await redis_client.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
            1, lock_key, owner,
        )


def _schedule_retry_or_fail(
    db: AsyncSession, *, campaign: Campaign, campaign_contact: CampaignContact, attempt_number: int, reason: str, backoff: list[int], now: datetime,
) -> None:
    if attempt_number >= campaign.max_attempts:
        campaign_contact.status = "failed"
        campaign_contact.next_attempt_at = None
        return
    scheduled_for = calculate_adaptive_retry_time(attempt_number, now, reason, backoff)
    db.add(RetryJob(workspace_id=campaign.workspace_id, campaign_contact_id=campaign_contact.id, reason=reason, scheduled_for=scheduled_for))
    campaign_contact.status = "retry_scheduled"
    campaign_contact.next_attempt_at = scheduled_for


async def run_dispatch_batch(db: AsyncSession, redis_client, settings: Settings, *, campaign_id: uuid.UUID, workspace_id: uuid.UUID) -> dict:
    """One batch iteration. Returns `{"reschedule_in_seconds": int | None, "completed": bool}`
    so the actor entrypoint (app/tasks.py) knows whether to self-enqueue again."""
    idle = {"reschedule_in_seconds": None, "completed": False}
    later = {"reschedule_in_seconds": SELF_RESCHEDULE_MAX_DELAY_S, "completed": False}
    # FOR NO KEY UPDATE serializes a campaign but still permits the mock
    # voice session to insert foreign keys from its own DB transaction.
    campaign = await db.scalar(select(Campaign).where(
        Campaign.id == campaign_id, Campaign.workspace_id == workspace_id,
    ).with_for_update(key_share=True))
    if not campaign or campaign.status != "active" or campaign.mode != "dry_run":
        return idle

    workspace = await db.get(Workspace, workspace_id)
    schedule = await db.scalar(select(CampaignSchedule).where(
        CampaignSchedule.workspace_id == workspace_id, CampaignSchedule.campaign_id == campaign_id,
    ))
    active_version = await db.scalar(select(Agent.published_version_id).where(
        Agent.workspace_id == workspace_id, Agent.id == campaign.agent_id, Agent.status == "active",
    ))
    now = datetime.now(UTC)
    if not workspace or not schedule or active_version != campaign.agent_version_id:
        campaign.status = "paused"
        return idle
    if schedule.ends_at and now >= schedule.ends_at:
        campaign.status = "completed"
        return {"reschedule_in_seconds": None, "completed": True}
    if schedule.starts_at and now < schedule.starts_at:
        return {"reschedule_in_seconds": clamp_seconds((schedule.starts_at - now).total_seconds()), "completed": False}
    try:
        zone = ZoneInfo(schedule.timezone)
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        campaign.status = "paused"
        return idle
    if not within_calling_hours(window_start=schedule.calling_window_start, window_end=schedule.calling_window_end,
                                days_of_week=schedule.days_of_week, tz_name=schedule.timezone, now=now):
        return later
    daily_limit = (campaign.retry_policy or {}).get("daily_call_limit", 100)
    if type(daily_limit) is not int or not 1 <= daily_limit <= 10000 or campaign.daily_budget_paise == 0:
        campaign.status = "paused"
        return idle
    midnight = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    dispatched = await db.scalar(
        select(func.count(CampaignAttempt.id)).join(CampaignContact, CampaignAttempt.campaign_contact_id == CampaignContact.id)
        .where(CampaignContact.workspace_id == workspace_id, CampaignContact.campaign_id == campaign_id,
               CampaignAttempt.workspace_id == workspace_id, CampaignAttempt.dispatched.is_(True),
               CampaignAttempt.created_at >= midnight)
    )
    if dispatched >= daily_limit:
        return later
    work_items = await _fetch_work_items(db, workspace_id=workspace_id, campaign_id=campaign_id, now=now)

    for campaign_contact, contact, retry_job in work_items:
        await _process_item(
            db, redis_client, settings, campaign=campaign, workspace=workspace, schedule=schedule,
            campaign_contact=campaign_contact, contact=contact, retry_job=retry_job,
        )

    # Is there more work right now (batch cap was hit)?
    more_now = await _fetch_work_items(db, workspace_id=workspace_id, campaign_id=campaign_id, now=now)
    if more_now:
        return {"reschedule_in_seconds": SELF_RESCHEDULE_MIN_DELAY_S, "completed": False}

    # Any future retry to wake up for?
    next_retry_result = await db.execute(
        select(func.min(RetryJob.scheduled_for))
        .join(CampaignContact, CampaignContact.id == RetryJob.campaign_contact_id)
        .where(
            CampaignContact.workspace_id == workspace_id, CampaignContact.campaign_id == campaign_id,
            RetryJob.executed_at.is_(None), RetryJob.cancelled_at.is_(None), RetryJob.scheduled_for > now,
        )
    )
    next_retry_at = next_retry_result.scalar_one_or_none()
    if next_retry_at is not None:
        delay = clamp_seconds((next_retry_at - now).total_seconds())
        return {"reschedule_in_seconds": delay, "completed": False}

    # Nothing left to do right now. If every contact has reached a terminal
    # state, the campaign is done; otherwise it just goes idle (e.g. blocked
    # on calling-hours with no scheduled wake-up — see module docstring) and
    # waits for a manual campaign action to resume it.
    unresolved_result = await db.execute(
        select(func.count(CampaignContact.id)).where(
            CampaignContact.workspace_id == workspace_id, CampaignContact.campaign_id == campaign_id,
            CampaignContact.status.not_in(["completed", "failed", "suppressed"]),
        )
    )
    if unresolved_result.scalar_one() == 0:
        campaign.status = "completed"
        await db.flush()
        return {"reschedule_in_seconds": None, "completed": True}

    return {"reschedule_in_seconds": None, "completed": False}
