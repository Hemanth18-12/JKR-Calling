"""Run the same shared engine as the live transport, with inference disabled or mocked."""
from uuid import uuid4

import pytest

from jkr_conversation.engine import process_turn
from jkr_conversation.schemas import ConversationPolicySnapshot
from jkr_conversation.state import new_conversation_state


class Offline:
    def __getattr__(self, name):
        pytest.fail(f"unexpected provider use: {name}")


def session(language="en-IN", inbound=True, **overrides):
    state = new_conversation_state(objective="book_appointment", language=language)
    state.update(live_real_call=True, inbound_call=inbound, business_identity="Garden Dental",
                 business_profile={"services": "Cleaning and root canals", "prices": "Cleaning 800 rupees"})
    state.update(overrides)
    return state


async def turn(state, text, client=None):
    return await process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(), state=state,
        customer_utterance=text, conversation_policy=ConversationPolicySnapshot(),
        business_identity=state["business_identity"], llm_client=client or Offline(),
    )


@pytest.mark.parametrize("language,text,word", [
    ("en-IN", "Can you solve a Java programming question?", "services"),
    ("te-IN", "జావా ప్రోగ్రామింగ్ సమస్య పరిష్కరించగలరా?", "సేవలు"),
    ("te-en-IN", "Java programming question solve చేస్తారా?", "services"),
    ("hi-IN", "जावा प्रोग्रामिंग का सवाल हल करो", "सेवाओं"),
    ("hi-en-IN", "Java programming question solve करेंगे?", "services"),
])
@pytest.mark.parametrize("inbound", [True, False])
async def test_unrelated(language, text, word, inbound):
    state = session(language, inbound)
    result = await turn(state, text)
    assert result.planner_reason == "business_redirect"
    assert "Garden Dental" in result.reply_text and word in result.reply_text
    assert not result.tool_calls_requested and not result.call_should_end
    assert result.state["known_fields"] == {}
    assert not result.state["last_turn_debug"]["rag_ran"]


async def test_stays_in_business_and_preserves_partial_slot():
    proposed = await turn(session(), "Book an appointment tomorrow")
    redirect = await turn(proposed.state, "Transfer me to another business")
    assert "Garden Dental" in redirect.reply_text and "time" in redirect.reply_text
    assert redirect.state["awaiting_field"] == "preferred_time"
    assert redirect.state["known_fields"]["preferred_date"] == "tomorrow"
    recap = await turn(redirect.state, "5 PM")
    assert recap.planner_reason == "confirm_appointment_slot"
    pause = await turn(recap.state, "Can you solve a Java programming question?")
    assert "pending_slot_iso" not in pause.state
    again = await turn(pause.state, "yes")
    assert again.planner_reason == "confirm_appointment_slot" and not again.tool_calls_requested
    assert "800" in (await turn(again.state, "How much is cleaning?")).reply_text


@pytest.mark.parametrize("text", ["Cancel my existing appointment", "Reschedule my booking for Friday at 6 PM",
                                  "నా అపాయింట్‌మెంట్ మార్చండి", "मेरा अपॉइंटमेंट रद्द करें"])
async def test_existing_change_requires_staff_verification(text):
    result = await turn(session(), text)
    assert result.planner_reason == "staff_change" and not result.tool_calls_requested
    assert not result.state.get("pending_slot_iso")
    yes = await turn(result.state, "yes")
    tool, = yes.tool_calls_requested
    assert tool.tool_name == "create_human_callback"
    assert tool.tool_input["packet"]["requires_staff_verification"] == text
    no = await turn(result.state, "no")
    assert no.call_should_end and not no.tool_calls_requested


@pytest.mark.parametrize("text", ["Call me back", "Speak to a manager", "Reschedule my appointment"])
async def test_disabled_callbacks_cannot_create_handoffs(text):
    result = await turn(session(callback_allowed=False), text)
    assert not result.tool_calls_requested
    assert "directly" in result.reply_text


async def test_safety_first():
    result = await turn(session(), "Stop calling me. Reschedule my booking.")
    assert result.call_should_end and not result.tool_calls_requested


@pytest.mark.parametrize("services,question", [
    ("Java programming classes", "Can you solve a Java programming question?"),
    ("Root canal treatment", "What is a root canal?"),
])
async def test_relevant_definition_still_goes_to_generator(services, question):
    class Relevant:
        async def complete_json(self, **kwargs):
            return {"turn_intent": "question", "question_type": "general_knowledge"}

        async def complete_text(self, *, system, **kwargs):
            assert "INBOUND ENQUIRY" in system and "General Knowledge" in system
            assert services in system
            return "Let me explain."

    result = await turn(session(business_profile={"services": services}), question, Relevant())
    assert "Let me explain" in result.reply_text and not result.tool_calls_requested


async def test_context_classifier_does_not_consume_a_booking_field():
    class ContextClient(Offline):
        async def complete_json(self, *, system, **kwargs):
            assert "Cleaning and root canals" in system
            return {"turn_intent": "question", "question_type": "unrelated",
                    "extracted_fields": {"preferred_date": "Friday"}}

    first = await turn(session(inbound=False), "Book an appointment tomorrow")
    result = await turn(first.state, "Who was born on Friday in 1740?", ContextClient())
    assert result.planner_reason == "business_redirect"
    assert result.state["known_fields"]["preferred_date"] == "tomorrow"
    assert not result.tool_calls_requested


async def test_callback_offer_expires_after_interruption():
    first = await turn(session(), "Cancel my existing appointment")
    interrupted = await turn(first.state, "How much is cleaning?")
    assert "staff_change_offer" not in interrupted.state
    assert not interrupted.tool_calls_requested
