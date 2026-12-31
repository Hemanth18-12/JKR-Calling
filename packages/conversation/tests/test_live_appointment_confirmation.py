from datetime import UTC, datetime
from uuid import uuid4

import pytest
from jkr_conversation.appointment_confirmation import guard_live_booking, recap_slot
from jkr_conversation.engine import process_turn
from jkr_conversation.schemas import ConversationPolicySnapshot, ExtractionResult, PlannerDecision

def decide(state, text, action="COMPLETE_OBJECTIVE", reason="all_fields_collected", **extraction):
    return guard_live_booking(PlannerDecision(action=action, reason=reason),
                              state=state, extraction=ExtractionResult(turn_intent="answer", **extraction),
                              utterance=text)

def booking_state():
    return {"objective": "book_appointment", "known_fields": {"preferred_date": "tomorrow", "preferred_time": "4 PM"}}

@pytest.mark.parametrize("reply, language", [("yes", "en-IN"), ("అవును", "te-IN"), ("हाँ", "hi-IN")])
def test_booking_requires_recap_then_explicit_yes(reply, language):
    state = booking_state()
    decision = decide(state, "please book it", appointment_confirmed=True)
    assert decision.reason == "confirm_appointment_slot"
    assert "4 PM" in recap_slot(state, language)
    assert decide(state, reply).reason == "appointment_slot_confirmed"

def test_missing_time_never_guessed():
    state = booking_state()
    del state["known_fields"]["preferred_time"]
    decision = decide(state, "book it", appointment_confirmed=True)
    assert decision.action == "ASK_FIELD"
    assert decision.target_field == "preferred_time"
    assert "preferred_time" not in state["known_fields"]

def test_changed_slot_requires_fresh_confirmation():
    state = booking_state()
    decide(state, "book it")
    state["known_fields"]["preferred_time"] = "5 PM"
    assert decide(state, "yes").reason == "confirm_appointment_slot"

def test_safety_stop_wins_over_yes():
    state = booking_state()
    decide(state, "book it")
    assert decide(state, "yes", action="SAFETY_STOP").action == "SAFETY_STOP"
    assert "pending_appointment_slot" not in state

def test_uncertain_or_negative_answer_cannot_book():
    state = booking_state()
    decide(state, "book it")
    assert decide(state, "yes but not now").reason != "appointment_slot_confirmed"
    assert decide(state, "no").reason == "appointment_declined"
    assert state["appointment_declined"]

def test_nonappointment_objective_unchanged():
    state = {"objective": "collect_feedback"}
    assert decide(state, "yes").reason == "all_fields_collected"


async def live_turn(text, state=None, **kwargs):
    return await process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(),
        state=state or {"live_real_call": True, "objective": "book_appointment",
                        "known_fields": {"reason_for_visit": "Consultation"}},
        customer_utterance=text, conversation_policy=ConversationPolicySnapshot(),
        now=datetime(2026, 12, 29, 8, tzinfo=UTC), **kwargs,
    )


@pytest.mark.parametrize("speech, answer, clock", [
    ("Tomorrow at 4 PM", "yes", "16:00"),
    ("రేపు ఉదయం ౯ గంటలకు", "అవును", "09:00"),
    ("రేపు 11:30 AMకి", "సరే book చేయండి", "11:30"),
    ("कल शाम ४ बजे", "हाँ", "16:00"),
    ("कल 4 PM", "हाँ book कर दीजिए", "16:00"),
])
async def test_live_slot_recap_then_exact_tool_request(speech, answer, clock):
    proposed = await live_turn(speech)
    assert proposed.planner_reason == "confirm_appointment_slot"
    assert not proposed.tool_calls_requested
    confirmed = await live_turn(answer, proposed.state)
    assert confirmed.planner_reason == "appointment_slot_confirmed"
    assert len(confirmed.tool_calls_requested) == 1
    tool = confirmed.tool_calls_requested[0]
    assert tool.tool_name == "book_appointment"
    assert tool.tool_input["require_exact_slot"] is True
    assert tool.tool_input["preferred_date"] == "2026-12-30"
    assert tool.tool_input["preferred_time"] == clock


async def test_unavailable_slot_requires_another_time():
    async def unavailable(slot):
        assert slot.isoformat() == "2026-12-30T16:00:00+05:30"
        return False

    result = await live_turn("Tomorrow 4 PM", check_availability=unavailable)
    assert result.planner_reason == "appointment_slot_unavailable"
    assert not result.tool_calls_requested
    assert "preferred_time" not in result.state["known_fields"]
    assert "pending_appointment_slot" not in result.state


@pytest.mark.parametrize("speech", ["tomorrow 4", "today at 9 AM", "tomorrow 4 PM or 5 PM", "कल ४ बजे"])
async def test_ambiguous_or_elapsed_slot_needs_clarification(speech):
    result = await live_turn(speech)
    assert result.state["awaiting_field"] == "preferred_time"
    assert not result.tool_calls_requested
    assert "pending_appointment_slot" not in result.state


async def test_interrupted_recap_requires_fresh_confirmation(monkeypatch):
    from jkr_conversation import rag
    from types import SimpleNamespace

    async def offline_search(*args, **kwargs):
        return [], False, SimpleNamespace(embedding_ms=0, vector_search_ms=0, total_ms=0)

    monkeypatch.setattr(rag, "search_knowledge_with_timing", offline_search)
    proposed = await live_turn("Tomorrow 4 PM")
    question = await live_turn("Where is the clinic?", proposed.state)
    assert question.planner_action == "DEFER_QUESTION"
    assert not question.tool_calls_requested
    resumed = await live_turn("yes", question.state)
    assert resumed.planner_reason == "confirm_appointment_slot"
    assert not resumed.tool_calls_requested
    confirmed = await live_turn("yes", resumed.state)
    assert confirmed.tool_calls_requested[0].tool_input["preferred_time"] == "16:00"


async def test_midnight_rollover_cannot_book_different_day():
    proposed = await live_turn("tomorrow at 4 PM")
    decision = guard_live_booking(
        PlannerDecision(action="COMPLETE_OBJECTIVE", reason="all_fields_collected"),
        state=proposed.state, extraction=ExtractionResult(turn_intent="answer"), utterance="yes",
        now=datetime(2026, 12, 29, 19, tzinfo=UTC),
    )
    assert decision.reason == "confirm_appointment_slot"


@pytest.mark.parametrize("objective", ["qualify_and_route", "qualify_lead", "book_appointment"])
async def test_no_more_questions_then_booking_request(objective):
    state = {"live_real_call": True, "objective": objective, "language": "en-IN",
             "awaiting_field": "preferred_callback_time", "known_fields": {"topic": "Consultation"}}
    if objective != "qualify_and_route":
        state["sales_stage"] = "interest"
    first = await live_turn("No, nothing.", state)
    assert not first.call_should_end and not first.tool_calls_requested
    assert "goodbye" not in first.reply_text.lower()
    second = await live_turn("I'd like to book an appointment tomorrow at 4 PM", first.state)
    assert second.state["objective"] == "book_appointment"
    assert "preferred_callback_time" not in second.state["known_fields"]
    assert "call you back" not in second.reply_text.lower()
    assert not second.tool_calls_requested
    if second.state.get("awaiting_field") == "reason_for_visit":
        second = await live_turn("Consultation", second.state)
    assert second.planner_reason == "confirm_appointment_slot"
    confirmed = await live_turn("yes", second.state)
    assert [tool.tool_name for tool in confirmed.tool_calls_requested] == ["book_appointment"]


async def test_booking_request_never_bypasses_stop_or_confirmation():
    state = {"live_real_call": True, "objective": "qualify_and_route", "language": "en-IN"}
    result = await live_turn("Don't call me again. I want an appointment.", state)
    assert result.planner_action == "SAFETY_STOP"
    assert not result.tool_calls_requested
    result = await live_turn("I need an appointment", state)
    assert result.state["objective"] == "book_appointment"
    assert not result.tool_calls_requested


@pytest.mark.parametrize("change", ["4 PM or 5 PM", "tomorrow at 4", "tomorrow or Friday"])
async def test_ambiguous_change_clears_previous_proposal(change):
    proposed = await live_turn("Tomorrow at 4 PM")
    changed = await live_turn(change, proposed.state)
    assert "pending_appointment_slot" not in changed.state
    assert not changed.tool_calls_requested
    assert not (await live_turn("yes", changed.state)).tool_calls_requested


async def test_explicit_decline_after_closing_check_finishes_without_booking():
    first = await live_turn("No, nothing.")
    final = await live_turn("No, thanks.", first.state)
    assert final.call_should_end
    assert not final.tool_calls_requested


async def test_yes_to_booking_offer_starts_booking_without_confirming_it():
    first = await live_turn("No, nothing.", {"objective": "qualify_and_route", "live_real_call": True})
    next_turn = await live_turn("Yes please", first.state)
    assert next_turn.state["objective"] == "book_appointment"
    assert not next_turn.call_should_end
    assert not next_turn.tool_calls_requested


@pytest.mark.parametrize("mode", ["legacy", "fast"])
async def test_dental_context_survives_repeated_booking_request(mode):
    state = {"live_real_call": True, "language": "en-IN", "objective": "book_appointment",
             "sales_stage": "interest", "product_label": "Dental care"}
    first = await live_turn("Can you book my appointment for today 5 o'clock?", state, engine_mode=mode)
    assert "5 AM or 5 PM" in first.reply_text
    second = await live_turn("You have called about dental care, right? Then I need to book that appointment only.",
                             first.state, engine_mode=mode)
    assert second.state["known_fields"]["preferred_date"] == "today"
    assert second.state["known_fields"]["reason_for_visit"] == "Dental care"
    assert not second.tool_calls_requested
    recap = await live_turn("PM", second.state, engine_mode=mode)
    assert "today at 5:00 PM" in recap.reply_text
    assert not recap.tool_calls_requested
    result = await live_turn("yes", recap.state, engine_mode=mode)
    assert result.tool_calls_requested[0].tool_input["preferred_time"] == "17:00"


async def test_goodbye_does_not_schedule_or_ask_again():
    first = await live_turn("Tomorrow at 4 PM")
    goodbye = await live_turn("Goodbye.", first.state)
    assert goodbye.call_should_end
    assert not goodbye.tool_calls_requested
    assert "?" not in goodbye.reply_text


def sales_state(language="en-IN"):
    from jkr_conversation.state import new_conversation_state

    return dict(new_conversation_state(objective="qualify_lead", language=language),
                live_real_call=True, sales_stage="interest", timezone="Asia/Kolkata")


async def test_real_call_interest_loop_transcript():
    state = sales_state()
    turns = []
    for text in ("Okay, enough.", "You can confirm my appointment.", "Yes. Yes. Yes.", "yes got the call"):
        result = await live_turn(text, state)
        turns.append(result)
        state = result.state
    assert all("would you be interested" not in turn.reply_text.lower() for turn in turns)
    assert all(not turn.tool_calls_requested and not turn.call_should_end for turn in turns)
    assert all(turn.state["sales_stage"] == "booking" for turn in turns[1:])
    assert state["product_interest"] == "interested"
    assert state["awaiting_field"] == "preferred_date"
    assert "preferred_date" not in state["known_fields"]


@pytest.mark.parametrize("language,text,field", [
    ("en-IN", "Confirm my appointment.", "preferred_date"),
    ("en-IN", "You can confirm my appointment.", "preferred_date"),
    ("en-IN", "Book my appointment.", "preferred_date"),
    ("en-IN", "I want to book an appointment.", "preferred_date"),
    ("en-IN", "Can I visit tomorrow?", "preferred_time"),
    ("en-IN", "Schedule my appointment.", "preferred_date"),
    ("en-IN", "Yes, book it.", "preferred_date"),
    ("te-en-IN", "Appointment book చేయండి.", "preferred_date"),
    ("te-en-IN", "రేపు appointment కావాలి.", "preferred_time"),
    ("te-IN", "రేపు అపాయింట్‌మెంట్ కావాలి.", "preferred_time"),
    ("hi-en-IN", "मेरा appointment बुक कर दीजिए।", "preferred_date"),
    ("hi-IN", "मेरा अपॉइंटमेंट बुक कर दीजिए।", "preferred_date"),
])
async def test_appointment_intent_leaves_sales(language, text, field):
    result = await live_turn(text, sales_state(language))
    assert result.state["sales_stage"] == "booking"
    assert result.state["awaiting_field"] == field
    assert not result.tool_calls_requested


async def test_slot_correction_and_verified_alternative_require_new_consent():
    checked = []

    async def available(slot):
        checked.append(slot.strftime("%Y-%m-%d %H:%M %z"))
        return slot.hour != 17 or slot.minute != 0

    result = await live_turn("Book my appointment tomorrow at 5 PM", sales_state(), check_availability=available)
    assert "5:30 PM" in result.reply_text and not result.tool_calls_requested
    changed = await live_turn("Actually, change it to 6 PM", result.state, check_availability=available)
    assert "tomorrow at 6:00 PM" in changed.reply_text and not changed.tool_calls_requested
    moved = await live_turn("Change it to Friday", changed.state, check_availability=available)
    assert "friday at 6:00 pm" in moved.reply_text.lower() and not moved.tool_calls_requested
    accepted = await live_turn("Yes. Yes. Yes.", moved.state, check_availability=available)
    assert len(accepted.tool_calls_requested) == 1
    assert checked == ["2026-12-30 17:00 +0530", "2026-12-30 17:30 +0530",
                       "2026-12-30 18:00 +0530", "2027-01-01 18:00 +0530", "2027-01-01 18:00 +0530"]


async def test_no_offer_without_calendar_evidence():
    async def unavailable(slot):
        return False if slot.minute == 0 else None

    result = await live_turn("Book my appointment tomorrow at 5 PM", sales_state(), check_availability=unavailable)
    assert "5:30" not in result.reply_text and "pending_slot_iso" not in result.state
    assert not result.tool_calls_requested


@pytest.mark.parametrize("text", ["No.", "Please end the call.", "Goodbye.", "Not interested."])
async def test_decline_during_scheduling(text):
    first = await live_turn("Confirm my appointment", sales_state())
    stopped = await live_turn(text, first.state)
    assert stopped.call_should_end and not stopped.tool_calls_requested


async def test_unverified_availability_never_requests_booking():
    async def unknown(slot):
        return None

    proposed = await live_turn("Book my appointment tomorrow at 5 PM", sales_state(), check_availability=unknown)
    assert proposed.planner_reason == "appointment_availability_unverified"
    assert "pending_slot_iso" not in proposed.state
    repeated = await live_turn("Yes. Yes. Yes.", proposed.state, check_availability=unknown)
    assert not repeated.tool_calls_requested and not proposed.tool_calls_requested


async def test_acknowledgment_never_confirms_pending_time():
    proposed = await live_turn("Book my appointment tomorrow at 5 PM", sales_state())
    repeated = await live_turn("yes got the call", proposed.state)
    assert not repeated.tool_calls_requested
    assert repeated.planner_reason == "confirm_appointment_slot"


async def test_repeated_affirmative_advances_only_one_sales_step():
    offer = await live_turn("Yes. Yes. Yes.", sales_state())
    assert offer.state["sales_stage"] == "offer"
    assert not offer.tool_calls_requested
    next_turn = await live_turn("Yes, book it.", offer.state)
    assert next_turn.state["awaiting_field"] == "preferred_date"
    assert not next_turn.tool_calls_requested


@pytest.mark.parametrize("text", ["Don't confirm my appointment", "Did you confirm my appointment?",
                                  "Can you check my existing appointment?", "I cannot visit tomorrow"])
def test_no_new_appointment_for_denial_or_status_question(text):
    from jkr_conversation.appointment_confirmation import requests_appointment

    assert not requests_appointment(text)
