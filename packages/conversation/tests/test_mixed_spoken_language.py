"""Offline language-profile regressions: no provider requests or phone calls."""
import pytest

from jkr_conversation.appointment_confirmation import guard_live_booking, recap_slot
from jkr_conversation.closing import build_closing_text, OBJECTIVE_COMPLETED
from jkr_conversation.engine import _detect_language_switch
from jkr_conversation.objectives import get_objective
from jkr_conversation.prompt_builder import _language_instruction, _fallback_text
from jkr_conversation.sales_flow import guard_sales, sales_opening, stage_question
from jkr_conversation.schemas import ExtractionResult, PlannerDecision


@pytest.mark.parametrize("product", ["Casual shirts", None])
def test_mixed_sales_opening_discloses_ai_and_uses_natural_english(product):
    mixed = sales_opening("Crazy Cloths", product, "te-en-IN")
    strict = sales_opening("Crazy Cloths", product, "te-IN")
    assert "Crazy Cloths" in mixed and "AI assistant" in mixed and "interest" in mixed
    assert "నుంచి" in mixed and "తరఫున" not in mixed
    assert "ఏఐ సహాయకుడిని" in strict and "interest" not in strict
    assert mixed.count("?") == 1
    if product:
        assert product in mixed
    else:
        assert "products and services" in mixed


@pytest.mark.parametrize("stage, term", [("date", "date"), ("offer", "appointment"), ("interest", "interest")])
def test_mixed_sales_questions_do_not_fall_back_to_formal_telugu(stage, term):
    assert term in stage_question(stage, "te-en-IN")
    assert term not in stage_question(stage, "te-IN")


@pytest.mark.parametrize("speech,current,expected", [
    ("తెలుగులో మాట్లాడండి", "te-IN", "te-IN"),
    ("రేపు ఉదయం", "te-IN", "te-IN"),
    ("రేపు 11 AMకి slot ఉందా?", "te-en-IN", "te-en-IN"),
    ("कल सुबह", "hi-IN", "hi-IN"),
    ("कल 11 बजे appointment", "hi-en-IN", "hi-en-IN"),
    ("Telugu + English", "te-IN", "te-en-IN"),
    ("pure Telugu", "te-en-IN", "te-IN"),
    ("Hindi only", "hi-en-IN", "hi-IN"),
    ("speak English", "te-en-IN", "en-IN"),
])
def test_language_switch_keeps_selected_variant_in_same_script(speech,current,expected):
    assert _detect_language_switch(speech, current) == expected


def test_mixed_field_question_and_closing_are_profile_specific_and_safe():
    objective = get_objective("book_appointment")
    decision = PlannerDecision(action="ASK_FIELD", reason="missing_appointment_slot", target_field="preferred_time")
    kwargs = dict(decision=decision, extraction=ExtractionResult(turn_intent="answer"), state={}, rag_chunks=[], objective=objective)
    assert "time" in _fallback_text(language="te-en-IN", **kwargs)
    assert "time" not in _fallback_text(language="te-IN", **kwargs)
    closing = build_closing_text(OBJECTIVE_COMPLETED, objective=objective, language="te-en-IN")
    assert "appointment details" in closing and "team confirm" in closing
    assert "book చేశాను" not in closing


def test_mixed_recap_requires_explicit_confirmation_and_never_claims_success():
    state = {"objective": "book_appointment", "known_fields": {"preferred_date": "రేపు", "preferred_time": "11 AM"}}
    kwargs = dict(state=state, extraction=ExtractionResult(turn_intent="answer"))
    decision = PlannerDecision(action="COMPLETE_OBJECTIVE", reason="all_fields_collected")
    assert guard_live_booking(decision, utterance="book చేయండి", **kwargs).reason == "confirm_appointment_slot"
    recap = recap_slot(state, "te-en-IN")
    assert "11 AM" in recap and "appointment book చేయనా" in recap
    assert guard_live_booking(decision, utterance="సరే book చేయండి", **kwargs).reason == "appointment_slot_confirmed"


def test_prompt_has_spoken_examples_for_mixed_only():
    mixed = _language_instruction("te-en-IN")
    assert "size కావాలి" in mixed and "details check" in mixed
    assert "size కావాలి" not in _language_instruction("te-IN")
    assert "Hinglish" in _language_instruction("hi-en-IN")


def test_interest_in_products_is_not_consent_to_schedule_appointment():
    state = {"sales_stage": "interest", "objective": "qualify_lead", "product_label": "Casual shirts"}
    decision = PlannerDecision(action="COMPLETE_OBJECTIVE", reason="all_fields_collected")
    extraction = ExtractionResult(turn_intent="answer")
    first = guard_sales(decision, state=state, extraction=extraction, utterance="interest ఉంది")
    assert first.reason == "sales_offer"
    repeated = guard_sales(decision, state=state, extraction=extraction, utterance="interest ఉంది")
    assert repeated.reason == "sales_wait_offer"
    assert state["sales_stage"] == "offer"
    assert state["objective"] == "qualify_lead"
