"""Fictional business examples. None of these fixtures describe an actual merchant."""
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from jkr_conversation.engine import process_turn
from jkr_conversation.sales_flow import outbound_opening
from jkr_conversation.schemas import ConversationPolicySnapshot
from jkr_conversation.state import new_conversation_state

NOW = datetime(2026, 12, 30, 4, tzinfo=UTC)
PROFILES = ("en-IN", "te-IN", "te-en-IN", "hi-IN", "hi-en-IN")


class NoInference:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected provider call {name}")


def conversation(profile, language="en-IN", business="Aaha Dental Care"):
    return {
        **new_conversation_state(objective="book_appointment", language=language),
        "live_real_call": True, "business_identity": business, "sales_stage": "permission",
        "business_profile": {"timezone": "Asia/Kolkata", **profile}, "started_at": NOW.isoformat(),
    }


async def turn(state, text, mode="legacy", now=NOW):
    result = await process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(), state=state, now=now,
        customer_utterance=text, conversation_policy=ConversationPolicySnapshot(max_call_duration_seconds=86400),
        llm_client=NoInference(), engine_mode=mode,
    )
    assert "extraction" not in result.latency_ms
    assert not result.tool_calls_requested
    return result


@pytest.mark.parametrize("language,text,marker", [
    ("en-IN", "Where is your hospital?", "address"),
    ("te-IN", "మీ ఆసుపత్రి ఎక్కడ ఉంది?", "చిరునామా"),
    ("te-en-IN", "మీ hospital ఎక్కడ ఉంది?", "address"),
    ("hi-IN", "आपका अस्पताल कहाँ है?", "पता"),
    ("hi-en-IN", "आपका hospital कहाँ है?", "address"),
])
async def test_branch_selection_and_memory(language, text, marker):
    state = conversation({"branches": [
        {"name": "East", "address": "Garden Road", "hours": "Daily", "landmark": "Post office"},
        {"name": "West", "address": "Lake Road", "hours": "Friday"},
    ]}, language)
    first = await turn(state, text)
    assert "Road" not in first.reply_text
    second = await turn(first.state, "East")
    assert marker in second.reply_text and "Garden Road" in second.reply_text
    assert "Post office" in second.reply_text and "Lake Road" not in second.reply_text
    third = await turn(second.state, "Hours?")
    assert "Daily" in third.reply_text and "Friday" not in third.reply_text
    assert third.state["last_turn_debug"]["business_source"] == "branches.hours"


@pytest.mark.parametrize("mode", ["legacy", "fast"])
@pytest.mark.parametrize("business,profile,question,answer", [
    ("Aaha Dental Care", {"prices": "Consultation one hundred rupees"}, "Tell me the price first", "one hundred"),
    ("Crazy Cloths", {"offer": "Free scarf with a coat", "offer_expires": "2026-12-30"}, "Any discounts?", "Free scarf"),
    ("Test Academy", {"facts": {"Admission deadlines": "July first"}}, "Admission deadline?", "July first"),
    ("Test Estates", {"facts": {"Amenities": "Gym and pool"}}, "What amenities are there?", "Gym and pool"),
    ("Test Online", {"facts": {"Warranty": "Two years"}}, "Warranty कितनी है?", "Two years"),
    ("Test Repairs", {"facts": {"Service areas": "North only"}}, "What areas do you cover?", "North only"),
])
async def test_verified_answers_without_llm_or_embedding(mode, business, profile, question, answer):
    result = await turn(conversation(profile, business=business), question, mode)
    assert answer in result.reply_text
    assert result.state["last_turn_debug"]["business_source"]
    assert not result.call_should_end and result.state["known_fields"] == {}


@pytest.mark.parametrize("expires", ["2026-12-30", "", "pending"])
async def test_expiry_is_checked_at_business_midnight(expires):
    state = conversation({"offer": "Free bag", "offer_expires": expires})
    result = await turn(state, "Any offers?", now=datetime(2026, 12, 30, 18, 30, tzinfo=UTC))
    assert "Free bag" not in result.reply_text
    assert "verify" in result.reply_text


async def test_question_interrupts_slot_confirmation_without_erasing_fields():
    state = conversation({"prices": "Consultation five hundred rupees"})
    recap = await turn(state, "Book my appointment for today at 5 PM")
    assert recap.state["pending_slot_iso"]
    answer = await turn(recap.state, "Tell me the price first")
    assert "five hundred" in answer.reply_text
    assert answer.state["known_fields"] == recap.state["known_fields"]
    assert "pending_slot_iso" not in answer.state


@pytest.mark.parametrize("text,reason", [
    ("Don't call again", "do_not_call"), ("ఫోన్ చేయకండి", "do_not_call"),
    ("कॉल मत करो", "do_not_call"), ("Wrong number", "wrong_number"),
])
async def test_stop_overrides_sales_and_pending_confirmation(text, reason):
    state = conversation({"services": "Repairs"})
    state["pending_confirmation"] = {"field": "reason_for_visit", "candidate_value": "Repairs"}
    answer = await turn(state, text)
    assert answer.end_reason == reason and answer.call_should_end


@pytest.mark.parametrize("language", PROFILES)
def test_objective_specific_outbound_opening(language):
    openings = {
        outbound_opening("Fictional Shop", objective, None, language)
        for objective in ("collect_feedback", "renewal_reminder", "qualify_and_route", "qualify_lead")
    }
    assert len(openings) == 4
    assert all("Fictional Shop" in text and "?" in text and "How can I help" not in text for text in openings)


@pytest.mark.parametrize("utterance", [
    "Call me tomorrow at 5 PM", "రేపు కాల్ చేయండి", "రేపు call చేయండి",
    "कल फोन कीजिए", "कल call कर दीजिए",
])
@pytest.mark.parametrize("enabled", [True, False])
async def test_callback_window_never_replaces_a_pending_slot(utterance, enabled):
    state = conversation({"services": "Fictional consultation"})
    recap = await turn(state, "Book my appointment for today at 5 PM")
    result = await process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(), state=recap.state, now=NOW,
        customer_utterance=utterance, conversation_policy=ConversationPolicySnapshot(human_transfer_enabled=enabled),
        llm_client=NoInference(),
    )
    assert result.planner_reason == "callback_requested"
    assert result.state["known_fields"] == recap.state["known_fields"]
    assert not result.state.get("pending_slot_iso")
    if enabled:
        tool, = result.tool_calls_requested
        assert tool.tool_name == "create_human_callback"
        assert tool.tool_input["packet"]["callback_request"] == utterance
    else:
        assert not result.tool_calls_requested


@pytest.mark.parametrize("text", [
    "Do not call me tomorrow", "Don't call me", "Call my manager", "Call me at +10000000000",
    "Call me to book an appointment", "Why did you call me?", "నాకు కాల్ చేయకండి", "मुझे कॉल मत करो",
])
def test_callback_parser_rejects_negation_and_forwarding(text):
    from jkr_conversation.policy import requests_callback
    assert not requests_callback(text)


@pytest.mark.parametrize("text,expected", [
    ("Where is your office?", None), ("Send me the location on WhatsApp", "East"),
    ("Do not send a location on WhatsApp", None), ("Send him the WhatsApp location", None),
    ("WhatsApp లో location పంపండి", "East"), ("WhatsApp पर लोकेशन भेजिए", "East"),
])
async def test_map_request_requires_explicit_channel_and_action(text, expected):
    state = conversation({"branches": [{"name": "East", "address": "Example Road", "maps_url": "https://maps.app.goo.gl/test"}]})
    result = await turn(state, text)
    assert result.state.get("requested_map_branch") == expected
    assert "goo.gl" not in result.reply_text


@pytest.mark.parametrize("language,question,slot", [
    ("en-IN", "Where is your hospital?", "Today at 5 PM."),
    ("te-IN", "మీ ఆసుపత్రి ఎక్కడ ఉంది?", "ఈరోజు సాయంత్రం 5 గంటలకు"),
    ("te-en-IN", "మీ hospital ఎక్కడ ఉంది?", "ఈరోజు 5 PM"),
    ("hi-IN", "आपका अस्पताल कहाँ है?", "आज शाम 5 बजे"),
    ("hi-en-IN", "Hospital कहाँ है?", "आज 5 PM"),
])
async def test_address_then_exact_slot_without_inference_or_implicit_consent(language, question, slot):
    state = conversation({"branches": [{"name": "East", "address": "Garden Road"}]}, language)
    answer = await turn(state, question)
    assert "Garden Road" in answer.reply_text and "?" in answer.reply_text
    recap = await turn(answer.state, slot)
    assert recap.state["pending_slot_iso"]
    assert not recap.call_should_end


DENTAL = {
    "description": "Family dentistry", "services": "Dental cleaning, fillings and braces",
    "prices": "Consultation 400 rupees; Dental cleaning 1000 rupees",
    "facts": {"Doctors": "Dr Rao", "Doctor availability": "Mon-Fri 9am", "FAQs": "Parking available"},
    "offer": "Cleaning 20% off", "offer_expires": "2026-12-31",
}


@pytest.mark.parametrize("question,expected", [
    ("Yes, you can talk now.", "fillings"),
    ("Yes, which services do you have? Can you tell me the details of the services?", "braces"),
    ("What is your company?", "Family dentistry"),
    ("Which doctors are available today?", "Mon-Fri"),
    ("What is the consultation fee?", "400"),
    ("How much does dental cleaning cost?", "1000"),
    ("Are there any discounts?", "20%"),
])
async def test_published_profile_live(question, expected):
    result = await turn(conversation(DENTAL), question)
    assert expected in result.reply_text
    assert "Would you be interested" not in result.reply_text


@pytest.mark.parametrize("mode", ["legacy", "fast"])
@pytest.mark.parametrize("question", [
    stem + punctuation
    for stem in (
        "What are your services", "What are your products", "What are your courses",
        "What services do you provide", "Tell me about your services", "Which services are available",
        "What all services do you have", "What are your dental services",
        "Can you explain your services", "What do you do",
    )
    for punctuation in ("", ".", "?")
])
async def test_services_question_after_permission_uses_catalog(mode, question):
    opening = await turn(conversation(DENTAL), "Yes?", mode)
    answer = await turn(opening.state, question, mode)
    assert answer.state["last_turn_debug"]["business_source"] == "services"
    assert "fillings" in answer.reply_text
    assert "would you be interested" not in answer.reply_text.casefold()
    assert not answer.call_should_end


async def test_repeat_then_correct_slot():
    first = await turn(conversation(DENTAL), "Which services do you provide?")
    second = await turn(first.state, "Explain the same information in Telugu.")
    third = await turn(second.state, "Explain it in Hindi.")
    assert "braces" in second.reply_text and "మా" in second.reply_text
    assert "braces" in third.reply_text and "हमारे" in third.reply_text
    booked = await turn(third.state, "Can you book an appointment tomorrow at 5 PM?")
    assert "5:00 PM" in booked.reply_text
    changed = await turn(booked.state, "Change that appointment to 6 PM.")
    assert "6:00 PM" in changed.reply_text and "5:00 PM" not in changed.reply_text


@pytest.mark.parametrize("language", PROFILES)
async def test_catalog_without_documents(language):
    result = await turn(conversation({"services": "Silk scarves"}, language, "Thread Shop"), "Which products do you sell?")
    assert "Silk scarves" in result.reply_text


def test_prompt_facts_filtered_and_bounded():
    from jkr_conversation.business_answers import approved_context
    state = conversation({**DENTAL, "offer_expires": "2026-12-29",
                          "facts": {**DENTAL["facts"], **{str(i): "x"*500 for i in range(20)}}})
    context = approved_context(state, "Do you have parking?", NOW)
    assert "Parking available" in context and "20%" not in context and len(context) <= 3200


async def test_unknown_service_is_not_quoted_as_cleaning(monkeypatch):
    from jkr_conversation import rag
    from types import SimpleNamespace

    async def no_match(*args, **kwargs):
        return [], False, SimpleNamespace(embedding_ms=0, vector_search_ms=0, total_ms=0)

    monkeypatch.setattr(rag, "search_knowledge_with_timing", no_match)

    class FakeProvider:
        async def complete_json(self, **kwargs):
            return None

        async def complete_text(self, *, system, **kwargs):
            assert "Parking available" in system and "Dental cleaning" in system
            assert "No Confident Match" not in system
            assert "Would you be interested?" not in system
            return "I don't have a verified price for whitening."

    result = await process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(), state=conversation(DENTAL), now=NOW,
        customer_utterance="How much does whitening cost?", conversation_policy=ConversationPolicySnapshot(),
        llm_client=FakeProvider(),
    )
    assert "whitening" in result.reply_text and "1000" not in result.reply_text
    assert not result.tool_calls_requested


@pytest.mark.parametrize("field,value", [
    ("address", "Your verified clinic address"), ("landmark", "Actual nearby landmark"),
    ("phone", "Example phone number"), ("address", " SAMPLE  business Address "),
])
async def test_form_examples_do_not_reach_speech_or_generation(field, value):
    from jkr_conversation.business_answers import approved_context

    branch = {"name": "East", "address": "Garden Road", field: value}
    result = await turn(conversation({"branches": [branch]}), "Where is your hospital located?")
    assert value.strip() not in result.reply_text
    assert value.strip() not in approved_context(result.state, "address", NOW)
    assert ("Garden Road" in result.reply_text) == (field != "address")
