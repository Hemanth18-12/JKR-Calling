"""Exercise the real planner and prompt builder with local provider doubles."""
from uuid import uuid4

import pytest

from jkr_conversation import engine, rag
from jkr_conversation.formatter import SpokenResponseFormatter
from jkr_conversation.schemas import ConversationPolicySnapshot, RagChunk
from jkr_conversation.state import new_conversation_state


class ConversationClient:
    def __init__(self, query, reply):
        self.query = query
        self.reply = reply
        self.system = ""

    async def complete_json(self, *, system, user, max_tokens):
        self.history = user
        return {"turn_intent": "question", "rewritten_query": self.query,
                "question_type": "business_knowledge" if self.query else "general_knowledge"}

    async def complete_text(self, *, system, user, max_tokens):
        self.system = system
        return self.reply


async def run_turn(state, utterance, client, history=None):
    return await engine.process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(), state=state,
        customer_utterance=utterance, conversation_policy=ConversationPolicySnapshot(),
        recent_turns=history, engine_mode="fast", llm_client=client,
    )


@pytest.mark.parametrize("language,topic,question,fact", [
    ("en-IN", "Evening course", "Is there a lab?", "The evening course includes a lab."),
    ("te-IN", "చొక్కా", "ఏ రంగులో ఉంది?", "చొక్కా నీలం రంగులో ఉంది."),
    ("hi-IN", "वापसी", "कितने दिन हैं?", "वापसी के लिए सात दिन हैं।"),
    ("hi-en-IN", "Headphones", "Warranty कितनी है?", "Headphones की warranty एक साल है।"),
    ("te-en-IN", "Root canal", "Cost ఎంత అండి?", "Root canalకి ₹5000 అవుతుంది అండి."),
])
async def test_follow_up_uses_only_relevant_knowledge(monkeypatch, language, topic, question, fact):
    async def search(db, **kwargs):
        assert kwargs["query"] == topic + " " + question
        return [
            RagChunk(uuid4(), uuid4(), "FAQ", fact, 0.9, 0.1),
            RagChunk(uuid4(), uuid4(), "Unrelated", "Discount 90%", 0.2, 0.8),
        ], True, rag.RagTiming(0, 0, 0)

    monkeypatch.setattr(rag, "search_knowledge_with_timing", search)
    state = new_conversation_state(objective="qualify_and_route", language=language)
    client = ConversationClient(topic + " " + question, fact)
    result = await run_turn(state, question, client, [{"speaker": "agent", "text": topic}])
    assert topic in client.history
    assert fact in client.system and "Discount" not in client.system
    assert len(result.rag_chunks) == 1
    assert result.reply_text == SpokenResponseFormatter(language=language).format(fact).text
    assert result.state["known_fields"] == {}
    assert result.state["language"] == language
    assert not result.tool_calls_requested


async def test_low_confidence_result_cannot_leak_into_spoken_fallback(monkeypatch):
    async def search(db, **kwargs):
        return [RagChunk(uuid4(), uuid4(), "Other", "Price is 999.", 0.1, 0.9)], False, rag.RagTiming(0, 0, 0)

    monkeypatch.setattr(rag, "search_knowledge_with_timing", search)
    state = new_conversation_state(objective="qualify_and_route", language="en-IN")
    client = ConversationClient("What is the fee?", None)
    result = await run_turn(state, "What is the fee?", client)
    assert "999" not in client.system and "999" not in result.reply_text
    assert "confirm" in result.reply_text
    assert not result.rag_chunks


async def test_definition_preserves_pending_confirmation():
    state = new_conversation_state(objective="book_appointment", language="te-en-IN")
    pending = {"field": "reason_for_visit", "candidate_value": "Root canal", "raw_value": "Root canal"}
    state.update(live_real_call=True, pending_confirmation=pending)
    client = ConversationClient(None, "Root canal అంటే పంటి లోపల చేసే treatment అండి.")
    result = await run_turn(state, "Root canal అంటే ఏంటి", client)
    assert result.state["pending_confirmation"] == pending
    assert result.state["field_ask_counts"] == {}
    assert "General Knowledge" in client.system
    assert not result.tool_calls_requested


async def test_question_containing_confirmation_substring_is_not_an_answer():
    state = new_conversation_state(objective="book_appointment", language="en-IN")
    state["pending_confirmation"] = {"field": "reason_for_visit", "candidate_value": "Root canal"}
    client = ConversationClient(None, "It is a dental treatment.")
    result = await run_turn(state, "What does that mean?", client)
    assert result.planner_action == "CONFIRM_FIELD"
    assert not result.state["known_fields"]
    assert result.reply_text == client.reply
