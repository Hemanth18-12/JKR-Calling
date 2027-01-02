from datetime import UTC, datetime
from uuid import uuid4

import pytest

from jkr_conversation.engine import process_turn
from jkr_conversation.schemas import ConversationPolicySnapshot
from jkr_conversation.state import new_conversation_state


def initial(language="en-IN"):
    return dict(new_conversation_state(objective="qualify_lead", language=language),
                started_at="2027-01-02T05:00:00+00:00", live_real_call=True, sales_stage="permission", timezone="Asia/Kolkata",
                business_identity="Example", business_profile={"services": "Cleaning, braces, checkups, fillings, crowns"})


async def turn(text, state=None, **options):
    return await process_turn(None, workspace_id=uuid4(), call_session_id=uuid4(), state=state or initial(),
                              customer_utterance=text, conversation_policy=ConversationPolicySnapshot(),
                              now=datetime(2027, 1, 2, 5, tzinfo=UTC), **options)


PROFILES = ["en-IN", "te-IN", "hi-IN", "te-en-IN", "hi-en-IN"]


@pytest.mark.parametrize("language,word", [
    (profile, word) for profile, words in zip(PROFILES, [
        ["Yes?", "okay", "sure", "yeah"], ["అవును", "సరే", "అవునండి", "హా"],
        ["हाँ", "हां", "हाँ जी", "ठीक है"], ["yes", "సరే అండి", "avunu", "okay"],
        ["हाँ", "sure", "haan", "जी हाँ"],
    ], strict=True) for word in words
])
async def test_opening(language, word):
    result = await turn(word, initial(language))
    assert "Cleaning" in result.reply_text and "crowns" not in result.reply_text
    assert not result.tool_calls_requested and result.state["sales_stage"] == "interest"


CLOCKS = ["5 PM", "5 p.m. IST", "5 p. m.", "five pm", "17:00", "5pm IST", "05:00 PM",
          "సాయంత్రం ఐదు గంటలకు", "शाम पाँच बजे", "शाम पांच बजे", "शाम ५ बजे", "సాయంత్రం ౫",
          "5 P M", "5 P.M.", "5:00 p.m.", "ఐదు pm", "पांच pm", "५ PM", "౫ pm", "5 P.M. I.S.T."]


@pytest.mark.parametrize("clock", CLOCKS)
async def test_schedule(clock):
    start = await turn("I want to book an appointment")
    proposal = await turn(f"On Sunday, {clock}", start.state)
    assert not proposal.tool_calls_requested and "03 January" in proposal.reply_text
    result = await turn("yes", proposal.state)
    tool, = result.tool_calls_requested
    assert tool.tool_name == "book_appointment"
    assert tool.tool_input["preferred_date"] == "2027-01-03"
    assert tool.tool_input["preferred_time"] == "17:00"


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("pause", ["wait", "one minute", "let me think", "hmm"])
async def test_resume_and_correct(profile, pause):
    start = await turn("Book an appointment", initial(profile))
    day = await turn("Sunday works.", start.state)
    assert day.state.get("awaiting_field") == "preferred_time"
    held = await turn(pause, day.state)
    assert held.planner_reason == "pause" and not held.tool_calls_requested
    recap = await turn("At 5 PM.", held.state)
    assert recap.planner_reason == "confirm_appointment_slot"
    change = await turn("make it Saturday", recap.state)
    corrected = await turn("Actually, make it Sunday instead of Saturday.", change.state)
    assert corrected.state["pending_appointment_slot"] == ["sunday", "5:00 PM"]
    assert not corrected.tool_calls_requested


@pytest.mark.parametrize("word", ["goodbye", "stop", "no thanks", "not interested", "I am busy",
                                  "Thank you.", "thanks", "ధన్యవాదాలు", "धन्यवाद", "शुक्रिया"])
async def test_end(word):
    result = await turn(word)
    if result.planner_reason == "thanks":
        assert "?" not in result.reply_text
        result = await turn(word, result.state)
    assert result.call_should_end and not result.tool_calls_requested


@pytest.mark.parametrize("word", ["I am not getting why...", "I don't understand", "why are you calling?",
                                   "what is this about", "I'm confused", "అర్థం కాలేదు", "ఎందుకు కాల్ చేశారు",
                                   "समझ नहीं आया", "क्यों फोन किया", "I'm not getting why"])
async def test_confusion(word):
    first = await turn(word)
    second = await turn(word, first.state)
    assert first.planner_reason == "purpose" and second.planner_reason == "choice"
    assert first.reply_text != second.reply_text and not second.tool_calls_requested


@pytest.mark.parametrize("text", ["IBM AESB", "IBM IST recognition message", "yes"])
async def test_unclear_recap(text):
    first = await turn("Book an appointment Sunday 5 pm")
    response = await turn(text, first.state, uncertain_transcript=text == "yes")
    assert response.planner_reason == "repeat" and not response.tool_calls_requested
    assert response.state["known_fields"]["preferred_date"] == "sunday"
    assert not response.state.get("pending_slot_iso")


async def test_offer_to_day_then_time():
    state = dict(initial(), sales_stage="offer")
    day = await turn("Sunday works", state)
    assert "sunday" in day.reply_text.lower() and "time" in day.reply_text
    assert day.state["objective"] == "book_appointment"
    result = await turn("At 5 PM", day.state)
    assert result.planner_reason == "confirm_appointment_slot"
    assert not result.tool_calls_requested


async def test_ambiguous_weekday():
    start = await turn("Book an appointment Sunday at 5 PM")
    changed = await turn("Next Sunday", start.state)
    assert not changed.state["known_fields"].get("preferred_date")
    assert not changed.state.get("pending_slot_iso")
    assert not changed.tool_calls_requested


async def test_workspace_isolation():
    a = await turn("Book an appointment Sunday 5 PM", initial())
    b = await turn("Book an appointment", dict(initial(), business_identity="Other", timezone="America/Chicago"))
    assert "preferred_date" not in b.state["known_fields"]
    changed = await turn("On Sunday, 5 p.m. IST", b.state)
    assert not changed.state.get("pending_slot_iso")
    assert a.state["pending_slot_iso"].endswith("+05:30")


async def test_low_confidence_time():
    start = await turn("Book an appointment Sunday")
    result = await turn("5 pm", start.state, uncertain_transcript=True)
    assert result.planner_reason == "repeat_time"
    assert not result.state.get("pending_slot_iso")


async def test_exhausted_date_prompts_never_create_callback():
    start = await turn("Book an appointment")
    start.state["field_ask_counts"]["preferred_date"] = 2
    result = await turn("At 5 PM", start.state)
    assert not result.tool_calls_requested
    assert result.planner_action != "HUMAN_HANDOFF"
    assert result.state["known_fields"]["preferred_time"] == "5:00 PM"

@pytest.mark.parametrize("reply", ["Yes, I confirm my appointment.", "Yes I confirm my appointment.", "I confirm my appointment."])
async def test_acceptance_explicit_confirmation_after_time_correction(reply):
    start = await turn("I want to book an appointment")
    day = await turn("Tomorrow works for me.", start.state)
    proposed = await turn("At 5 PM IST.", day.state)
    assert proposed.planner_reason == "confirm_appointment_slot"
    assert not proposed.tool_calls_requested
    corrected = await turn("Actually, change it to 6 PM.", proposed.state)
    assert corrected.planner_reason == "confirm_appointment_slot"
    assert not corrected.tool_calls_requested
    confirmed = await turn(reply, corrected.state)
    tool, = confirmed.tool_calls_requested
    assert tool.tool_name == "book_appointment"
    assert tool.tool_input["preferred_date"] == "2027-01-03"
    assert tool.tool_input["preferred_time"] == "18:00"


@pytest.mark.parametrize("reply", ["Do I confirm my appointment?", "Yes, I confirm my appointment?", "I confirm my appointment if it is free.", "I do not confirm my appointment."])
def test_acceptance_qualified_confirmation_is_not_consent(reply):
    from jkr_conversation.appointment_confirmation import _YES, booking_answer
    assert booking_answer(reply) not in _YES


@pytest.mark.parametrize("text,reason", [
    ("IBM AESB.", "repeat"), ("At 5 PM IST IBM IST recognition message.", "repeat"),
    ("I'll be right back.", "pause"), ("Wait, I have another question.", "pause"), ("Wait", "pause"),
])
async def test_interruption_preserves_corrected_time_without_authorizing(text, reason):
    slot = await turn("Book an appointment Sunday at 6 PM")
    result = await turn(text, slot.state)
    assert result.planner_reason == reason
    assert result.state["known_fields"]["preferred_time"] == "6:00 PM"
    assert not result.state.get("pending_slot_iso") and not result.tool_calls_requested


@pytest.mark.parametrize("text", ["No", "వద్దు", "नहीं", "Stop"])
async def test_negative_short_reply_never_books(text):
    slot = await turn("Book an appointment Sunday at 6 PM")
    result = await turn(text, slot.state)
    assert result.call_should_end and not result.tool_calls_requested


@pytest.mark.parametrize("text,clock", [
    ("At 5 p.m. IST.", "5:00 PM"), ("5 PM", "5:00 PM"), ("6 PM IST", "6:00 PM"),
    ("ఆదివారం సాయంత్రం ఐదు గంటలకు", "5:00 PM"), ("रविवार शाम पाँच बजे", "5:00 PM"),
])
async def test_short_day_then_explicit_time(text, clock):
    first = await turn("Book an appointment")
    day = await turn("Sunday", first.state)
    result = await turn(text, day.state)
    assert result.state["pending_appointment_slot"][1] == clock
    changed = await turn("Actually tomorrow", result.state)
    assert changed.state["pending_appointment_slot"] == ["tomorrow", clock]
    assert not changed.tool_calls_requested
