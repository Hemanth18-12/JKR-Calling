import pytest
from jkr_conversation.sales_flow import guard_sales, product_label, sales_opening
from jkr_conversation.formatter import clean_spoken_text, strip_for_streaming_chunk
from jkr_conversation.schemas import ExtractionResult, PlannerDecision

def advance(state, text, **kw):
    return guard_sales(PlannerDecision(action="COMPLETE_OBJECTIVE", reason="all_fields_collected"),
        state=state, extraction=ExtractionResult(turn_intent="answer", **kw), utterance=text)

@pytest.mark.parametrize("lang,yes,no", [("en-IN","yes","not interested"), ("te-IN","అవును","ఆసక్తి లేదు"), ("hi-IN","हाँ","नहीं")])
def test_interest_then_appointment_offer(lang,yes,no):
    state={"sales_stage":"interest","objective":"qualify_lead","product_label":"Winter jackets"}
    opening=sales_opening("Example Shop","Winter jackets",lang)
    assert "Winter jackets" in opening and "Example Shop" in opening
    assert "Hemanth" not in opening and "discount" not in opening.lower()
    assert advance(state,yes).reason=="sales_offer"
    assert state["objective"]=="qualify_lead"
    assert advance(state,yes).reason=="sales_date"
    assert state["objective"]=="book_appointment"
    assert "preferred_date" not in state["known_fields"]
    assert "preferred_time" not in state["known_fields"]
    state={"sales_stage":"interest","objective":"book_appointment"}
    assert advance(state,no).reason=="sales_declined"

def test_question_does_not_count_as_interest():
    state={"sales_stage":"interest","objective":"book_appointment"}
    assert advance(state,"yes but what is the price?",detected_question=True).reason=="sales_wait_interest"
    assert state["sales_stage"]=="interest"

def test_product_only_from_explicit_label():
    assert product_label("Product: Winter jackets\n20% discount")=="Winter jackets"
    assert product_label("20% discount") is None
    assert product_label("Product: Jackets 20% discount") is None

@pytest.mark.parametrize("text,expected", [
    ("...",""),("dot dot dot",""),(". . .",""),("***",""),
    ("Hello... are you interested?","Hello are you interested?"),
    ("Price is 12.50.","Price is 12.50."),
    ("నమస్కారం… మీకు ఆసక్తి ఉందా?","నమస్కారం మీకు ఆసక్తి ఉందా?"),
    ("नमस्कार... क्या आपको रुचि है?","नमस्कार क्या आपको रुचि है?"),
])
def test_speech_cleanup(text,expected):
    assert clean_spoken_text(text)==expected
    assert strip_for_streaming_chunk(text)==expected
