import uuid

from app.dialer import (
    calculate_adaptive_retry_time,
    clamp_seconds,
    next_retry_delay_minutes,
    pick_customer_reply,
    retry_reason_for_outcome,
    should_stop_conversation,
    simulate_connect_outcome,
)

# Fixed, not uuid.uuid4() — the function is documented as deterministic
# specifically so tests are reproducible; a random contact_id here would
# make test_simulate_connect_outcome_varies_by_attempt_number genuinely
# flaky (an ~0.15% chance per run of landing in the "answered" bucket all
# 29 times, since that bucket is 80% wide) — caught live via a real CI-style
# flake, not reasoned out in advance. See docs/IMPLEMENTATION_CHECKLIST.md.
_CONTACT_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")


def test_simulate_connect_outcome_is_deterministic():
    first = simulate_connect_outcome(_CONTACT_ID, 1)
    second = simulate_connect_outcome(_CONTACT_ID, 1)
    assert first == second


def test_simulate_connect_outcome_varies_by_attempt_number():
    outcomes = {simulate_connect_outcome(_CONTACT_ID, n) for n in range(1, 100)}
    # Not every attempt should land the same bucket — proves attempt_number
    # actually participates in the hash rather than being ignored. Range
    # widened to 100 (0.8^100 is negligible) rather than relying on a
    # specific contact_id alone to rule out flakiness.
    assert len(outcomes) > 1


def test_simulate_connect_outcome_only_valid_values():
    for n in range(1, 50):
        assert simulate_connect_outcome(_CONTACT_ID, n) in {"answered", "no_answer", "busy", "provider_error"}


def test_simulate_connect_outcome_mostly_answered():
    outcomes = [simulate_connect_outcome(_CONTACT_ID, n) for n in range(1, 200)]
    answered_ratio = outcomes.count("answered") / len(outcomes)
    assert answered_ratio > 0.6


def test_retry_reason_for_outcome_maps_known_values():
    assert retry_reason_for_outcome("no_answer") == "no_answer"
    assert retry_reason_for_outcome("busy") == "busy"
    assert retry_reason_for_outcome("provider_error") == "provider_error"


def test_retry_reason_for_outcome_defaults_to_provider_error():
    assert retry_reason_for_outcome("something_unexpected") == "provider_error"


def test_next_retry_delay_minutes_uses_backoff_schedule():
    backoff = [30, 120, 480]
    assert next_retry_delay_minutes(1, backoff) == 30
    assert next_retry_delay_minutes(2, backoff) == 120
    assert next_retry_delay_minutes(3, backoff) == 480


def test_next_retry_delay_minutes_clamps_beyond_schedule_length():
    backoff = [30, 120]
    assert next_retry_delay_minutes(5, backoff) == 120


def test_next_retry_delay_minutes_falls_back_when_empty():
    assert next_retry_delay_minutes(1, []) == 30


def test_pick_customer_reply_round_robins():
    replies = [pick_customer_reply(i) for i in range(12)]
    assert replies[0] == replies[6]
    assert len(set(replies)) > 1


def test_should_stop_conversation_true_on_close_action():
    assert should_stop_conversation({"next_best_action": "close_conversation"}) is True


def test_should_stop_conversation_false_otherwise():
    assert should_stop_conversation({"next_best_action": "ask_question"}) is False
    assert should_stop_conversation({}) is False


def test_clamp_seconds_respects_bounds():
    assert clamp_seconds(1) == 5
    assert clamp_seconds(10_000) == 300
    assert clamp_seconds(60) == 60


def test_calculate_adaptive_retry_time_shifts_buckets():
    from datetime import datetime, timezone
    # 05:30 UTC is 11:00 IST (Morning bucket)
    morning_utc = datetime(2026, 9, 10, 5, 30, tzinfo=timezone.utc)
    scheduled = calculate_adaptive_retry_time(1, morning_utc, "no_answer", [30, 120])
    # 14:30 IST is 09:00 UTC
    assert scheduled.hour == 9
    assert scheduled.minute == 0

    # Non no_answer/busy reasons use standard backoff
    error_scheduled = calculate_adaptive_retry_time(1, morning_utc, "provider_error", [30, 120])
    assert (error_scheduled - morning_utc).total_seconds() == 30 * 60


async def test_campaign_rejects_unverified_live_session(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock
    from app import dialer

    client = MagicMock()
    client.post = AsyncMock()
    client.post.return_value = MagicMock()
    client.post.return_value.json.return_value = {
        "call_id": str(uuid.uuid4()), "conversation_state": {"is_mock": False},
    }
    http = MagicMock()
    http.return_value.__aenter__.return_value = client
    monkeypatch.setattr(dialer.httpx, "AsyncClient", http)
    outcome = await dialer._run_mock_call(
        dialer.Settings(), workspace_id=uuid.uuid4(), campaign_id=uuid.uuid4(),
        contact_id=uuid.uuid4(), contact_name="Test", agent_id=uuid.uuid4(),
    )
    assert outcome is None
    assert client.post.await_count == 1


async def test_dispatch_live_unsupported_before_provider_work(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app import dialer

    db, redis = AsyncMock(), AsyncMock()
    db.scalar.return_value = SimpleNamespace(status="active", mode="live")
    provider = AsyncMock()
    monkeypatch.setattr(dialer, "_run_mock_call", provider)
    result = await dialer.run_dispatch_batch(db, redis, dialer.Settings(_env_file=None, enable_live_calls=True),
                                             campaign_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    assert result == {"completed": False, "reschedule_in_seconds": None}
    provider.assert_not_called()
    db.get.assert_not_called()


async def test_daily_limit_and_invalid_zone_block_dispatch(monkeypatch):
    from datetime import time
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app import dialer

    for timezone, limit, count, expected in [
        ("Asia/Kolkata", 3, 3, 300),
        ("BadTimezone", 3, 0, None),
        ("Asia/Kolkata", 0, 0, None),
    ]:
        db, redis = AsyncMock(), AsyncMock()
        campaign = SimpleNamespace(mode="dry_run", status="active", agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4(),
                                   retry_policy={"daily_call_limit": limit}, daily_budget_paise=100)
        schedule = SimpleNamespace(timezone=timezone, starts_at=None, ends_at=None,
                                   calling_window_start=time.min, calling_window_end=time.max, days_of_week=list(range(7)))
        db.scalar.side_effect = [campaign, schedule, campaign.agent_version_id, count]
        fetch = AsyncMock()
        monkeypatch.setattr(dialer, "_fetch_work_items", fetch)
        result = await dialer.run_dispatch_batch(db, redis, dialer.Settings(_env_file=None),
                                                 campaign_id=uuid.uuid4(), workspace_id=uuid.uuid4())
        assert result["reschedule_in_seconds"] == expected
        fetch.assert_not_called()


async def test_suppressed_retry_is_cancelled_without_dispatch(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    from app import dialer

    campaign = SimpleNamespace(id=uuid.uuid4())
    cc = SimpleNamespace(id=uuid.uuid4(), attempt_count=1, status="retry_scheduled")
    retry = SimpleNamespace(cancelled_at=None, executed_at=None)
    db = MagicMock(flush=AsyncMock())
    redis = AsyncMock()
    monkeypatch.setattr(dialer, "run_safety_gate", AsyncMock(return_value=[{"check": "not_suppressed", "passed": False}]))
    await dialer._process_item(db, redis, dialer.Settings(_env_file=None), campaign=campaign,
                               workspace=SimpleNamespace(id=uuid.uuid4()), schedule=None,
                               campaign_contact=cc, contact=SimpleNamespace(), retry_job=retry)
    assert cc.status == "suppressed" and retry.cancelled_at and not retry.executed_at
    assert not db.add.call_args.args[0].dispatched
    redis.set.assert_not_called()
