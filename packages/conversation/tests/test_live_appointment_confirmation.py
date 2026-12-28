import pytest
from jkr_conversation.appointment_confirmation import guard_live_booking, recap_slot
from jkr_conversation.schemas import ExtractionResult, PlannerDecision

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
