"""Regression tests for Phase 2 & 3 multilingual, safety, chunking, and latency fixes.

100% offline — zero network calls, zero paid provider credits, zero phone calls.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from jkr_conversation import (
    _shared_http,
    appointment_confirmation,
    business_answers,
    engine,
    formatter,
    objections,
    policy,
    prompt_builder,
    rag,
    sales_flow,
    state,
)
from jkr_conversation.schemas import ConversationPolicySnapshot, ExtractionResult, PlannerDecision
from jkr_conversation.speakable_chunker import SpeakableChunker
from jkr_conversation.spoken_values import spoken_values
from jkr_conversation.streaming_llm import (
    LLMFailureClass,
    LLMResponseFailed,
    TextDelta,
    stream_openai_chat_completion,
)
from jkr_conversation.streaming_response import StreamingResponseAssembler

NOW = datetime(2026, 12, 30, 4, tzinfo=UTC)


def test_confirmation_response_avoids_substring_false_positives():
    # "ha" inside "thank"/"what", "no" inside "know"/"tomorrow" must never match.
    assert policy.detect_confirmation_response("thank you") is None
    assert policy.detect_confirmation_response("what does that mean") is None
    assert policy.detect_confirmation_response("I don't know") is None
    assert policy.detect_confirmation_response("tomorrow works") is None
    assert policy.detect_confirmation_response("yes, no wait") is None

    for yes in ("avunu", "avunandi", "అవునండి", "హాం", "sari", "సరే అండి", "हाँ जी", "ठीक है", "yes", "ha"):
        assert policy.detect_confirmation_response(yes) == "confirm", yes
    for no in ("ledu", "లేదు", "వద్దు", "కాదు", "నహి", "nahi", "नहीं", "no"):
        assert policy.detect_confirmation_response(no) == "reject", no


def test_acknowledgement_strips_trailing_punctuation():
    phrases = ConversationPolicySnapshot().accidental_interruption_phrases
    for utterance in ("okay.", "hmm...", "అవును!", "theek hai।", "right,"):
        assert policy.is_acknowledgement_only(utterance, phrases=phrases) is True, utterance


def test_appointment_confirmation_rejects_negations_and_short_question_words():
    assert policy.detect_appointment_confirmation("please don't confirm the appointment") is False
    assert policy.detect_appointment_confirmation("do not book my appointment") is False
    assert policy.detect_appointment_confirmation("cancel my appointment") is False
    assert policy.detect_appointment_confirmation("అపాయింట్‌మెంట్ కన్ఫర్మ్ వద్దు") is False
    assert policy.detect_appointment_confirmation("show me why confirm the appointment") is False
    assert policy.detect_appointment_confirmation("yes please confirm the appointment") is True


def test_objections_word_boundaries_and_no_false_action_claims():
    # Substrings inside normal English words must not trigger price/competitor/human objections.
    assert objections.detect_objections("I feel your feedback form is accurate and ideal") == []
    assert objections.detect_objections("Are you an AI agent?") == []
    assert objections.CAT_HUMAN_REQUEST in objections.detect_objections("Connect me to a human agent")
    assert objections.CAT_APPOINTMENT_DOUBTS == "appointment_doubts"

    # Cancellation and WhatsApp fallbacks must never falsely claim the action already succeeded.
    for lang in ("en-IN", "te-IN", "te-en-IN", "hi-IN", "hi-en-IN"):
        cancel_msg = objections.get_spoken_objection_fallback(objections.CAT_CANCEL, language=lang)
        assert "రద్దు చేశాము" not in cancel_msg
        assert "रद्द कर दिया है" not in cancel_msg
        wa_msg = objections.get_spoken_objection_fallback(objections.CAT_SEND_DETAILS, language=lang)
        assert "వెంటనే పంపుతాము" not in wa_msg
        assert "तुरंत भेज देता हूँ" not in wa_msg
        assert "right away" not in wa_msg.lower()


def test_formatter_safe_abbreviations_and_currency_normalization():
    fmt = formatter.SpokenResponseFormatter(language="en-IN", max_sentences=5)
    result = fmt.format("Say yes or no. Check Dr. Rao for appt. No. 5, cost Rs. 1,500.50 and INR 200.")
    assert "number." not in result.text
    assert "yes or no." in result.text
    assert "Doctor Rao" in result.text
    assert "appointment" in result.text
    assert "number 5" in result.text
    assert "1500 rupees and 50 paise" in result.text
    assert "200 rupees" in result.text
    assert "foo_bar_baz" in formatter.strip_for_streaming_chunk("Use `foo_bar_baz` and foo_bar_baz")


def test_spoken_values_streaming_chunk_with_language():
    cleaned = formatter.strip_for_streaming_chunk("Dr. Rao fee ₹1,500.50.", language="en-IN")
    assert cleaned == "Doctor Rao fee 1500 rupees and 50 paise."


def test_chunker_respects_urls_abbreviations_ellipses_double_danda_and_words():
    chunker = SpeakableChunker()
    assert chunker.feed("Visit https://maps.app.goo.gl/abc for directions.") == [
        "Visit https://maps.app.goo.gl/abc for directions."
    ]
    assert chunker.feed("Please meet Dr. Rao today.") == ["Please meet Dr. Rao today."]
    assert chunker.feed("Wait... let me check.") == ["Wait... let me check."]
    assert chunker.feed("नमस्ते जी॥ आप कैसे हैं?") == ["नमस्ते जी॥", "आप कैसे हैं?"]

    ws_chunker = SpeakableChunker(max_chunk_chars=25)
    parts = ws_chunker.feed("one two three four five six seven eight")
    assert parts[0] == "one two three four five"  # cut on whitespace, not mid-word


async def test_streaming_assembler_skips_empty_cleaned_chunks_and_empty_deltas():
    async def stream():
        yield TextDelta(text="")
        yield TextDelta(text="https://maps.app.goo.gl/onlyurl.")
        yield TextDelta(text="   ***   .")
        yield TextDelta(text="Real reply here.")

    seen = []
    result = await StreamingResponseAssembler().run(stream(), on_chunk=lambda c: seen.append(c.text))
    assert seen == ["Real reply here."]
    assert result.full_text == "Real reply here."


async def test_streaming_llm_catches_split_think_tag_and_length_exhaustion(monkeypatch):
    class _Resp:
        status_code = 200

        def __init__(self, lines):
            self._lines = lines

        async def aiter_lines(self):
            for line in self._lines:
                yield line

    class _Ctx:
        def __init__(self, lines):
            self._lines = lines

        async def __aenter__(self):
            return _Resp(self._lines)

        async def __aexit__(self, *args):
            return False

    class _Client:
        def __init__(self, lines):
            self._lines = lines
            self.captured = None

        def stream(self, method, url, *, headers, json):
            self.captured = json
            return _Ctx(self._lines)

    split_client = _Client([
        'data: {"choices":[{"delta":{"content":"<th"}}]}',
        'data: {"choices":[{"delta":{"content":"ink>secret"}}]}',
        "data: [DONE]",
    ])
    monkeypatch.setattr("jkr_conversation.streaming_llm.get_shared_http_client", lambda: split_client)
    events = [
        e async for e in stream_openai_chat_completion(
            api_key="k", model="openai/gpt-oss-20b", system="s", user="u", max_tokens=700, groq=True
        )
    ]
    assert split_client.captured["max_completion_tokens"] == 700
    assert isinstance(events[-1], LLMResponseFailed)
    assert events[-1].failure_class == LLMFailureClass.INVALID_REQUEST

    len_client = _Client([
        'data: {"choices":[{"delta":{},"finish_reason":"length"}]}',
        "data: [DONE]",
    ])
    monkeypatch.setattr("jkr_conversation.streaming_llm.get_shared_http_client", lambda: len_client)
    events2 = [
        e async for e in stream_openai_chat_completion(
            api_key="k", model="openai/gpt-oss-20b", system="s", user="u", max_tokens=150, groq=True
        )
    ]
    assert isinstance(events2[-1], LLMResponseFailed)
    assert events2[-1].failure_class == LLMFailureClass.PROVIDER_INTERNAL


async def test_shared_http_client_keepalive_and_loop_isolation():
    c1 = _shared_http.get_shared_http_client()
    c2 = _shared_http.get_shared_http_client()
    assert c1 is c2
    assert _shared_http._DEFAULT_LIMITS.keepalive_expiry == 60.0
    await _shared_http.close_shared_http_client()
    assert c1.is_closed


def test_language_switch_preserves_codemix_and_honors_native_script_english_request():
    # Short mixed question must not permanently flip te-en-IN / hi-en-IN to en-IN.
    assert engine._detect_language_switch("what is the price?", "te-en-IN") is None
    assert engine._detect_language_switch("can you check?", "hi-en-IN") is None
    # Explicit English request in Devanagari or Telugu script switches to en-IN.
    assert engine._detect_language_switch("इंग्लिश में बात कीजिए", "hi-IN") == "en-IN"
    assert engine._detect_language_switch("ఇంగ్లీష్ లో మాట్లాడండి", "te-IN") == "en-IN"
    assert engine._detect_language_switch("tenglish please", "te-IN") == "te-en-IN"
    assert engine._detect_language_switch("hinglish please", "hi-IN") == "hi-en-IN"
    # Full English sentence still switches to en-IN.
    assert engine._detect_language_switch("are you even a real person right now?", "te-en-IN") == "en-IN"


def test_prompt_builder_has_no_telugu_leakage_in_english_or_hindi_prompts():
    decision = PlannerDecision(action="ASK_FIELD", reason="missing_required_field", target_field="preferred_date")
    extraction = ExtractionResult(turn_intent="answer")
    obj = prompt_builder.objectives.get_objective("book_appointment")
    en_sys, _ = prompt_builder._build_prompt(
        decision=decision, extraction=extraction, state={}, rag_chunks=[], objective=obj,
        business_identity="Aaha Dental Care", language="en-IN", recent_turns=[],
    )
    hi_sys, _ = prompt_builder._build_prompt(
        decision=decision, extraction=extraction, state={}, rag_chunks=[], objective=obj,
        business_identity="Aaha Dental Care", language="hi-IN", recent_turns=[],
    )
    assert "సరే అండి" not in en_sys
    assert "సరే అండి" not in hi_sys
    assert "never invent" in en_sys.lower()


def test_rag_hindi_danda_and_no_statement_false_positives():
    assert rag.first_sentence("परामर्श शुल्क पाँच सौ रुपये है। क्लिनिक सुबह नौ बजे खुलता है।") == "परामर्श शुल्क पाँच सौ रुपये है।"
    assert rag.looks_like_a_question("फीस कितनी है") is True
    assert rag.looks_like_a_question("మీ బ్రాంచ్ ఎక్కడ ఉంది") is True
    assert rag.looks_like_a_question("Evening time works for me") is False
    assert rag.looks_like_a_question("I am available tomorrow") is False


def test_natural_openings_and_requests_map_politeness():
    assert "తరఫున" not in sales_flow.sales_opening("Aaha Dental Care", "Dental checkup", "te-IN")
    assert "తరఫున" not in sales_flow.outbound_opening("Aaha Dental Care", "renewal_reminder", None, "te-IN")
    assert "తిరుగు పిలుపు" not in sales_flow.outbound_opening("Aaha Dental Care", "callback", None, "te-IN")
    assert "की AI assistant" not in sales_flow.outbound_opening("Aaha Dental Care", "qualify_and_route", None, "hi-en-IN")
    assert business_answers.requests_map("Could you please send the Google Maps link on WhatsApp?") is True


def test_extract_slot_uncertain_fields_are_lists_and_meridiem_handles_afternoon():
    ext = ExtractionResult(turn_intent="answer")
    out = appointment_confirmation.extract_slot(ext, "tomorrow 4 PM or 5 PM", {})
    assert isinstance(out.uncertain_fields["preferred_time"], list)
    state_dict: dict = {}
    out_hi = appointment_confirmation.extract_slot(ext, "कल ४ बजे", state_dict)
    assert state_dict["ambiguous_clock"] == "4:00"
    resolved = appointment_confirmation.extract_slot(ext, "दोपहर", state_dict)
    assert resolved.extracted_fields["preferred_time"] == "4:00 PM"


def test_classify_provisional_outcome_handles_not_interested():
    s = state.new_conversation_state(objective="book_appointment", language="en-IN")
    s["known_fields"] = {"reason_for_visit": "Consultation"}
    s["objective_status"] = "not_interested"
    assert "not_interested" in state.TERMINAL_OBJECTIVE_STATUSES
    assert state.classify_provisional_outcome(s) == ("not_interested", "not_qualified")


async def test_engine_treats_none_availability_as_unverified_and_deduplicates_handoff():
    async def unknown_availability(_slot):
        return None

    res = await engine.process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(),
        state={"live_real_call": True, "objective": "book_appointment", "language": "en-IN",
               "known_fields": {"reason_for_visit": "Consultation"}},
        customer_utterance="Tomorrow at 4 PM",
        conversation_policy=ConversationPolicySnapshot(),
        now=NOW,
        check_availability=unknown_availability,
    )
    assert res.planner_reason == "appointment_availability_unverified"
    assert not res.tool_calls_requested
    assert "pending_slot_iso" not in res.state
    assert "verify" in res.reply_text.lower()

    # Existing successful handoff receipt prevents emitting duplicate tool call.
    handoff_state = {
        "live_real_call": True,
        "objective": "qualify_and_route",
        "language": "en-IN",
        "tool_results": {"create_human_callback": {"handoff_id": str(uuid4())}},
    }
    handoff_res = await engine.process_turn(
        None, workspace_id=uuid4(), call_session_id=uuid4(),
        state=handoff_state,
        customer_utterance="Please let me speak to a real person",
        conversation_policy=ConversationPolicySnapshot(human_transfer_enabled=True),
        now=NOW,
    )
    assert handoff_res.planner_action == "HUMAN_HANDOFF"
    assert handoff_res.tool_calls_requested == []


def test_spoken_values_rupees_and_rs():
    assert spoken_values("Fee is Rs. 1,500.50", "en-IN") == "Fee is 1500 rupees and 50 paise"
    assert spoken_values("Fee is ₹2,000", "te-IN") == "Fee is 2000 రూపాయలు"
