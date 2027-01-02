"""process_turn() — the one entrypoint both services/voice-worker's
conversation_engine.py and services/api's live_call/service.py call. Pure
orchestration: extract -> backstop -> fold-into-state (incl. domain
confirmation resolution) -> plan -> retrieve-if-needed -> generate ->
format. Never persists CallTurn/CallEvent/tool executions itself (the
caller already owns that, with its own transport-specific timing/DB-session
needs) — this function only decides what should happen and returns it. It
DOES stage TranscriptCorrectionEvent rows on the passed-in `db` session
(the caller's existing transaction), same as rag.py already touches `db`
for retrieval — correction telemetry has nowhere else to be written from.
"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from jkr_db.models.calls import TranscriptCorrectionEvent
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_conversation import (
    business_answers,
    business_scope,
    domain_vocabulary,
    extractor,
    fast_router,
    formatter,
    objectives,
    planner,
    policy,
    prompt_builder,
    rag,
)
from jkr_conversation.llm_client import LLMClient, get_default_client
from jkr_conversation.schemas import (
    ConversationPolicySnapshot,
    ConversationTurnResult,
    DomainTermSnapshot,
    ExtractionResult,
    FieldExtraction,
    PlannerDecision,
    ToolCallRequest,
)
from jkr_conversation.streaming_response import CancellationToken, SpeakableChunk

# Actions that mean the call is over — engine-level, not caller-specific.
# HUMAN_HANDOFF is deliberately NOT here: the mock/Test Lab path continues
# the session after an acknowledged handoff (matching today's behavior,
# where submit_user_turn returns but the call stays in_progress); a caller
# without real warm-transfer capability (live_call) can choose to treat
# planner_action == "human_handoff" as a close on its own, which is exactly
# what it does — see services/api/app/modules/live_call/service.py.
# CONFIRM_FIELD and DEFER_QUESTION are both, by construction, never
# terminal — they exist specifically to keep the conversation open.
_TERMINAL_ACTIONS = {"SAFETY_STOP", "COMPLETE_OBJECTIVE"}

_END_REASON_BY_PLANNER_REASON = {
    "do_not_call_requested": "do_not_call",
    "wrong_number": "wrong_number",
    "all_fields_collected": "objective_completed",
    "appointment_slot_confirmed": "objective_completed",
    "sales_declined": "objective_completed",
    "max_turns_reached": "max_turns_reached",
    "max_duration_reached": "max_duration_reached",
}

# A domain-normalization ratio at/above this is trusted as "clearly the
# right term" under confirm_low_confidence — below it, confirm even if the
# field isn't flagged critical. Deliberately the same bar domain_normalizer
# itself doesn't apply (that module only decides "is this candidate worth
# surfacing at all," not "is it good enough to trust silently").
STRONG_MATCH_THRESHOLD = 0.93


def _requires_confirmation(behavior: str, *, criticality: str, semantic_confidence: float | None) -> bool:
    """Crosses ConversationPolicy.confirmation_behavior (packages/db/jkr_db/
    models/agents.py's enum) against one field's own criticality/match-
    quality. Called once per domain-matched field, every turn — this is
    what makes confirmation_behavior an actually-enforced setting instead
    of a DB column nothing reads."""
    if behavior == "confirm_none":
        return False
    if behavior == "confirm_all":
        return True
    if behavior == "confirm_low_confidence":
        return semantic_confidence is not None and semantic_confidence < STRONG_MATCH_THRESHOLD
    # "confirm_critical" (the DB default) and any unrecognized value both
    # fall back to this — the safest behavior for an unknown future enum value.
    return criticality == "critical"


def _record_correction_event(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    call_session_id: uuid.UUID,
    agent_id: uuid.UUID | None,
    domain_term_id: uuid.UUID | None,
    raw_value: str,
    candidate_value: str | None,
    correction_method: str | None,
    semantic_confidence: float | None,
    sequence_index: int,
    customer_confirmed: bool | None,
    accepted_term: str | None,
) -> None:
    db.add(
        TranscriptCorrectionEvent(
            workspace_id=workspace_id,
            call_session_id=call_session_id,
            agent_id=agent_id,
            domain_term_id=domain_term_id,
            sequence_index=sequence_index,
            raw_text=raw_value,
            raw_term=raw_value,
            candidate_term=candidate_value,
            accepted_term=accepted_term,
            correction_method=correction_method or "fuzzy_alias_match",
            confidence=semantic_confidence,
            customer_confirmed=customer_confirmed,
        )
    )


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TELUGU_RE = re.compile(r"[\u0C00-\u0C7F]")
_ASCII_WORD_RE = re.compile(r"\b[a-z]+\b")

_ENGLISH_SWITCH_TRIGGERS = (
    "in english", "speak english", "talk in english", "english please",
    "english lo", "english mein", "english me", "switch to english", "comfortable in english",
    "can we talk in english", "can we speak in english", "talk english",
    "इंग्लिश में", "अंग्रेजी में", "ఇంగ్లీష్‌లో", "ఇంగ్లీష్ లో", "ఇంగ్లీషులో",
)
_HINDI_SWITCH_TRIGGERS = (
    "in hindi", "speak hindi", "talk in hindi", "hindi please",
    "hindi me", "hindi mein", "switch to hindi", "comfortable in hindi",
    "can we talk in hindi", "can we speak in hindi", "talk hindi", "हिन्दी में", "हिंदी में",
    "hindi me baat", "hindi mein baat",
)
_TELUGU_SWITCH_TRIGGERS = (
    "in telugu", "speak telugu", "talk in telugu", "telugu please",
    "telugu lo", "switch to telugu", "comfortable in telugu",
    "can we talk in telugu", "can we speak in telugu", "talk telugu", "తెలుగులో",
    "telugu lo matladandi", "तेलुगु में",
)
_TELUGU_MARKERS = frozenset({
    "nenu", "meeru", "andi", "enti", "cheppandi", "kavali", "undi", "ledu",
    "eppudu", "ela", "vaddu", "chala", "mariyu", "tho", "lo", "ki", "ku",
    "ani", "kuda", "unnaru", "unnadu", "unnadi", "unna", "avunu", "kaadu",
    "sari", "sare", "cheyyandi", "pampandi", "oka", "nunchi", "gurinchi",
})
_HINDI_MARKERS = frozenset({
    "mai", "aap", "kya", "hai", "karna", "chahiye", "nahi", "hoga", "batao",
    "kaise", "kab", "kuch", "bahut", "aur", "ko", "ke", "tha", "thi", "the",
    "haan", "ji", "kripya", "baat", "bhej", "abhi",
})
_ENGLISH_GRAMMAR_WORDS = frozenset({
    "are", "you", "even", "a", "real", "how", "do", "i", "know", "this", "is",
    "legit", "and", "not", "some", "what", "why", "can", "the", "my", "we",
    "would", "please", "could", "should", "wait", "just", "get", "look",
})


def _detect_language_switch(utterance: str, current_lang: str) -> str | None:
    if not utterance or not utterance.strip():
        return None
    from jkr_conversation.language import get_language_profile
    current = get_language_profile(current_lang)
    lowered = utterance.strip().lower()

    def matching_profile(base: str) -> str:
        return current.code if current.base_language == base else f"{base}-en-IN"

    # 1. Explicit request to switch language (checked before script detection so
    # "इंग्लिश में" / "ఇంగ్లీష్ లో" switches to English instead of Hindi/Telugu).
    if any(t in lowered for t in ("hindi only", "pure hindi", "only hindi", "सिर्फ हिंदी", "केवल हिंदी")):
        return "hi-IN"
    if any(t in lowered for t in ("telugu only", "pure telugu", "only telugu", "తెలుగు మాత్రమే")):
        return "te-IN"
    if any(t in lowered for t in ("tenglish", "telugu and english", "english and telugu", "telugu english mix", "telugu-english", "telugu + english")):
        return "te-en-IN"
    if any(t in lowered for t in ("hinglish", "hindi and english", "english and hindi", "hindi english mix", "hindi-english", "hindi + english")):
        return "hi-en-IN"
    if any(t in lowered for t in _ENGLISH_SWITCH_TRIGGERS):
        return "en-IN"
    if any(t in lowered for t in _HINDI_SWITCH_TRIGGERS):
        return matching_profile("hi")
    if any(t in lowered for t in _TELUGU_SWITCH_TRIGGERS):
        return matching_profile("te")

    # 2. Script detection
    if _DEVANAGARI_RE.search(utterance):
        return matching_profile("hi")
    if _TELUGU_RE.search(utterance):
        return matching_profile("te")

    # 3. Pure English utterance detection (caller speaks English without Telugu/Hindi markers).
    # For code-mixed calls (te-en-IN / hi-en-IN), require a fuller English sentence so
    # short mixed queries like "what is the price?" don't permanently drop code-mixing.
    tokens = set(_ASCII_WORD_RE.findall(lowered))
    has_telugu = bool(tokens & _TELUGU_MARKERS)
    has_hindi = bool(tokens & _HINDI_MARKERS)
    grammar_hits = len(tokens & _ENGLISH_GRAMMAR_WORDS)

    if current_lang != "en-IN" and not has_telugu and not has_hindi:
        if current.code_mixed:
            if len(tokens) >= 5 and grammar_hits >= 3:
                return "en-IN"
        elif grammar_hits >= 2:
            return "en-IN"

    return None


async def process_turn(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    call_session_id: uuid.UUID,
    state: dict,
    customer_utterance: str,
    conversation_policy: ConversationPolicySnapshot,
    business_identity: str = "",
    transcript_confidence: float | None = None,
    recent_turns: list[dict] | None = None,
    llm_client: LLMClient | None = None,
    agent_id: uuid.UUID | None = None,
    now: datetime | None = None,
    engine_mode: str = "legacy",  # P3.5 — "legacy" | "fast"; see docs/P3_5_CONVERSATION_ENGINE_RESULTS.md
    # P5 — "complete" (default) is byte-identical to pre-P5 behavior; see
    # prompt_builder.generate()'s own docstring-level comment on these same
    # four params for why each is a no-op unless response_mode=="streaming".
    response_mode: str = "complete",  # "complete" | "streaming"
    on_speakable_chunk: Callable[[SpeakableChunk], Awaitable[None] | None] | None = None,
    cancellation_token: CancellationToken | None = None,
    # P10 §42 — threaded straight through to prompt_builder.generate()'s own
    # response-style hint; see that module's _brevity_instruction(). Zero
    # effect below this codebase's ADAPTIVE_BREVITY_INTERRUPT_THRESHOLD, so
    # every existing call site (which never passes this) is unaffected.
    recent_interrupt_count: int = 0,
    uncertain_transcript: bool = False,
    check_availability: Callable[[datetime], Awaitable[bool | None]] | None = None,
) -> ConversationTurnResult:
    now = now or datetime.now(UTC)
    client = llm_client if llm_client is not None else get_default_client()
    latency_ms: dict[str, int] = {}
    new_state = dict(state)
    if isinstance(new_state.get("business_profile"), dict):
        from jkr_db.business_evidence import public_profile
        new_state["business_profile"] = public_profile(new_state["business_profile"])
    new_state["turn_count"] = new_state.get("turn_count", 0) + 1
    sequence_index = new_state["turn_count"]

    # Mid-call language switch: detect explicit switch requests or script changes
    detected_lang = _detect_language_switch(customer_utterance, current_lang=new_state.get("language", "en-IN"))
    if detected_lang and detected_lang != new_state.get("language"):
        new_state["language"] = detected_lang

    # P3.5 fast path: a small set of high-confidence, zero-LLM turns (do-not-
    # call, wrong-number, human-handoff, pending-confirmation yes/no,
    # acknowledgement-only) never reach extractor.extract() at all when
    # engine_mode=="fast" — see fast_router.py for exactly which cases and
    # why the rest deliberately fall through to real extraction. engine_mode
    # defaults to "legacy", under which fast_router is never even imported-
    # from at runtime here, so behavior is byte-identical to before this phase.
    t0 = time.perf_counter()
    from jkr_conversation.appointment_confirmation import (
        _MERIDIEM_REPLIES, _YES as _BOOKING_YES, _NO as _BOOKING_NO,
        booking_answer, booking_detail, explicit_slot_reply, requests_appointment,
    )

    from jkr_conversation.listening import BUSY, THANKS, short_reply
    from jkr_conversation.sales_flow import YES, NO, SALES_OBJECTIVES

    live = new_state.get("live_real_call")
    answer = booking_answer(customer_utterance)

    # Question intonation is permission to continue only at the opening.
    if new_state.get("sales_stage") == "permission" and answer.rstrip("?") in YES:
        answer = answer.rstrip("?")
    thanked = new_state.pop("customer_thanked", False)
    closing_check = live and new_state.pop("asked_to_finish", False)
    pending_slot = new_state.get("pending_appointment_slot")
    accepting_slot = pending_slot and answer in _BOOKING_YES
    booking_request = live and not accepting_slot and (requests_appointment(customer_utterance) or (
        closing_check and answer in {
            "yes", "yes please", "sure", "ok", "okay", "avunu", "avunandi",
            "అవును", "అవునండి", "హా", "హాం", "సరే", "हाँ", "हां", "हाँ जी", "ठीक है",
        }
    ))
    no_more = live and answer in {
        "okay, enough", "okay enough", "ok enough", "ok, enough", "enough",
        "no, nothing", "no nothing", "nothing", "nothing else", "nothing else thanks",
        "that's all", "that is all", "no that's all",
        "ఏం లేదు", "ఇంకేం లేదు", "అంతే", "అంతే అండి", "कुछ नहीं", "और कुछ नहीं", "बस", "बस इतना ही",
    }
    finish = closing_check and (no_more or answer in {
        "no", "no thanks", "no, thanks", "no thank you", "nope", "finish", "goodbye", "bye",
        "ledu", "vaddu", "లేదు", "లేదండి", "వద్దు", "వద్దండి", "నహి", "नहीं", "नही", "नहीं चाहिए",
    })
    goodbye = live and answer in {
        "end the call", "please end the call", "hang up", "stop calling", "stop",
        "goodbye", "bye", "good bye", "bye bye", "ok bye", "okay bye", "thanks bye", "thank you bye", "thank you, goodbye", "thank you goodbye",
        "వీడ్కోలు", "ఉంటాను", "సరే ఉంటాను", "బై", "బాయ్", "బాయ్ అండి", "బై అండి", "సెలవు",
        "अलविदा", "बाय", "अच्छा बाय", "धन्यवाद नमस्ते",
    }
    if live and (answer in BUSY or (answer in THANKS and (thanked or closing_check))):
        goodbye = True
    elif live and answer in THANKS:
        new_state["customer_thanked"] = True
    booking_context = live and new_state.get("objective") == "book_appointment"
    after_address = new_state.pop("asked_slot_after_address", False)
    if live and new_state.get("sales_stage") == "offer" and booking_detail(answer):
        booking_request = True
    if booking_context and after_address and explicit_slot_reply(answer):
        booking_request = True
    scheduling = booking_context and (new_state.get("sales_stage") == "booking" or pending_slot)
    acknowledgment = answer in _BOOKING_YES or answer in {"yes got the call", "yes, got the call", "yes i got the call"}
    if scheduling and answer in NO:
        goodbye = True
    slot_response = booking_context and (
        explicit_slot_reply(answer)
        or (new_state.get("ambiguous_clock") and answer in _MERIDIEM_REPLIES)
        or (scheduling and (booking_detail(answer) or acknowledgment or answer in _BOOKING_NO))
    )

    # The text preview uses a simulated session, with no live sales state.
    # Recognize its opening without enabling live tools or changing billing.
    preview_opening = (
        new_state.get("is_mock") and sequence_index == 1
        and new_state.get("objective") in SALES_OBJECTIVES and new_state.get("business_profile")
    )
    permission_given = (
        (preview_opening or (live and new_state.get("sales_stage") == "permission"))
        and answer in {
            "yes", "sure", "okay", "ok", "yes please", "yes, you can talk now", "yes you can talk now",
            "you can talk now", "yes, go ahead", "go ahead", "మాట్లాడండి", "అవును", "हाँ बोलिए", "हाँ",
        }
    )
    sales_response = (
        live
        and not new_state.get("pending_confirmation")
        and new_state.get("sales_stage") in {"permission", "interest", "offer"}
        and (permission_given or answer in YES | NO)
    )
    safety = live and (policy.detect_do_not_call(answer) or policy.detect_wrong_number(answer)
                       or policy.detect_human_handoff(answer))
    callback = (live or new_state.get("is_mock")) and not safety and policy.requests_callback(customer_utterance)
    inbound = bool(live and new_state.get("inbound_call"))
    callback_allowed = not inbound or new_state.get("callback_allowed", True) is True
    can_offer = callback_allowed and conversation_policy.human_transfer_enabled
    staff_request = new_state.pop("staff_change_offer", None)
    if inbound and staff_request and not safety:
        if answer in {"yes", "yes please", "sure", "అవును", "అవునండి", "సరే", "हाँ", "हां", "हाँ जी"}:
            callback = True
            booking_request = False
        elif answer in NO:
            goodbye = True
    # Unexplained initialisms during slot collection are not appointment details.
    tokens = customer_utterance.rstrip(" .!,").split()
    # Recognizer annotations sometimes leak into the same final as a clock.
    # Keep the previous fields and revoke the recap instead of replacing the time.
    if scheduling and re.search(r"\b(?:recognition message|transcription failed|unintelligible)\b", answer):
        uncertain_transcript = True
    if (scheduling and not (slot_response or callback or booking_request or answer in YES | NO)
            and len(tokens) >= 2 and all(
                token.isascii() and token.isalpha() and token.isupper() and 2 <= len(token) <= 5
                for token in tokens[:2]
            ) and not any(c.isdigit() for c in customer_utterance)
            and not customer_utterance.endswith("?")):
        uncertain_transcript = True
    listening = None
    if live and not (safety or goodbye):
        if uncertain_transcript:
            callback = booking_request = slot_response = sales_response = False
        if not callback:
            listening = short_reply(answer.rstrip("?"), new_state, uncertain_transcript)
    boundary = listening
    if (live or new_state.get("is_mock")) and not (
        safety or callback or finish or goodbye or no_more or slot_response or sales_response
    ):
        boundary = listening or business_scope.boundary(
            new_state, answer, business=business_identity,
            allow_callback=can_offer and conversation_policy.max_response_sentences >= 2,
        )
    if boundary:
        booking_request = False
    business_answer = boundary
    if preview_opening and permission_given and (intro := business_answers.overview(new_state, now)):
        business_answer = business_answers.BusinessAnswer("services", intro, "overview")
    elif not (boundary or callback or safety or booking_request or no_more or finish or goodbye or slot_response or sales_response):
        business_answer = business_answers.answer_question(new_state, customer_utterance, now)
    if business_answer:
        extraction = ExtractionResult(turn_intent="question", detected_question=True, is_mock=bool(new_state.get("is_mock")), turn_path="fast_path")
        fast_path_hit = True
    elif callback or safety or sales_response or booking_request or no_more or finish or goodbye or slot_response:
        # Safety flags are applied by the unconditional policy backstop below.
        extraction = ExtractionResult(turn_intent="answer", is_mock=False, turn_path="fast_path")
        fast_path_hit = True
    elif not live and policy.detect_appointment_confirmation(customer_utterance):
        extraction = ExtractionResult(turn_intent="answer", appointment_confirmed=True, turn_path="fast_path")
        fast_path_hit = True
    elif engine_mode == "fast":
        extraction = fast_router.route(customer_utterance=customer_utterance, state=new_state, conversation_policy=conversation_policy)
        fast_path_hit = extraction is not None
    else:
        extraction = None
        fast_path_hit = False
    latency_ms["fast_router"] = int((time.perf_counter() - t0) * 1000)

    domain_terms: list[DomainTermSnapshot] = []
    if not fast_path_hit:
        t0 = time.perf_counter()
        if agent_id is not None:
            domain_terms = await domain_vocabulary.load_domain_terms(db, workspace_id=workspace_id, agent_id=agent_id)
        latency_ms["domain_vocabulary"] = int((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        extraction = await extractor.extract(
            customer_utterance=customer_utterance,
            state=new_state,
            llm_client=client,
            domain_terms=domain_terms,
            acknowledgement_phrases=conversation_policy.accidental_interruption_phrases,
            recent_turns=recent_turns,
        )
        latency_ms["extraction"] = int((time.perf_counter() - t0) * 1000)

    assert extraction is not None  # guaranteed by the if/else above; narrows for mypy
    extraction = policy.apply_backstop(extraction, raw_text=customer_utterance)
    if (live and extraction.question_type == "unrelated" and not boundary
            and not (extraction.do_not_call or extraction.wrong_number or extraction.wants_human)):
        # Same extraction call, no extra provider round trip. Don't apply a stray date,
        # consent or field correction from an unrelated question.
        business_answer = boundary = business_scope.redirect(new_state, business_identity)
        extraction = ExtractionResult(turn_intent="question", detected_question=True, question_type="unrelated",
                                      is_mock=extraction.is_mock, turn_path=extraction.turn_path)
    if boundary:
        # An interrupted confirmation cannot be inferred from a request about another subject.
        extraction = replace(extraction, appointment_confirmed=False)
    if booking_request and not (extraction.do_not_call or extraction.wrong_number or extraction.wants_human):
        if new_state.get("objective") != "book_appointment" or new_state.get("sales_stage") in {"permission", "interest", "offer"}:
            from jkr_conversation.state import new_conversation_state

            booking = new_conversation_state(objective="book_appointment", language=new_state.get("language", "en-IN"))
            for key in ("objective", "known_fields", "field_confidence", "awaiting_field", "field_ask_counts",
                        "pending_confirmation", "uncertain_fields", "appointment_readiness", "objective_status"):
                new_state[key] = booking[key]
            service = new_state.get("product_label") or new_state.get("service_name")
            new_state["known_fields"]["reason_for_visit"] = service or "Consultation"
        new_state["sales_stage"] = "booking"
        new_state["product_interest"] = "interested"
        new_state.pop("pending_appointment_slot", None)
        new_state.pop("pending_slot_iso", None)
        new_state.pop("reopened_from_closing", None)
    if live and not callback and new_state.get("objective") == "book_appointment":
        from jkr_conversation.appointment_confirmation import extract_slot
        if new_state.get("ambiguous_clock") and booking_request and not any(c.isdigit() for c in customer_utterance):
            # A restatement of the same booking intent is not a new slot.
            extraction = replace(extraction, extracted_fields={}, uncertain_fields={})
        else:
            extraction = extract_slot(extraction, customer_utterance, new_state)
        if booking_request:
            extraction = replace(extraction, appointment_confirmed=False)

    # --- fold extraction results into state -------------------------------
    known_fields = dict(new_state.get("known_fields", {}))
    field_confidence = dict(new_state.get("field_confidence", {}))
    uncertain = set(new_state.get("uncertain_fields", []))
    if live and new_state.get("objective") == "book_appointment":
        if booking_request:
            known_fields.setdefault("reason_for_visit", new_state.get("product_label") or new_state.get("service_name") or "Consultation")
        for field in ("preferred_date", "preferred_time"):
            if field in extraction.uncertain_fields:
                known_fields.pop(field, None)
                field_confidence.pop(field, None)
            elif field in extraction.extracted_fields:
                uncertain.discard(field)

    # 1. Resolve a field that was already pending confirmation before this
    # turn started (staged on a prior turn, below). The customer's reply
    # this turn settles it unless the caller asked a question instead. Confirm writes
    # the candidate value; reject/correction both leave it unwritten (still
    # "missing"), and a correction's actual new value flows through the
    # per-field loop below like anything else stated this turn.
    pending = new_state.get("pending_confirmation")
    if pending and extraction.confirmation_response is not None:
        field = pending.get("field")
        response = extraction.confirmation_response
        is_real_correction = pending.get("raw_value") != pending.get("candidate_value")
        if response == "confirm":
            accepted = pending.get("candidate_value") or pending.get("raw_value")
            known_fields[field] = accepted
            field_confidence[field] = 0.95  # explicitly confirmed by the customer
            if is_real_correction:
                _record_correction_event(
                    db, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
                    domain_term_id=pending.get("domain_term_id"), raw_value=pending.get("raw_value", ""),
                    candidate_value=pending.get("candidate_value"), correction_method=pending.get("correction_method"),
                    semantic_confidence=pending.get("semantic_confidence"), sequence_index=sequence_index,
                    customer_confirmed=True, accepted_term=accepted,
                )
        elif is_real_correction:  # "reject" or "correction" — original candidate not accepted as-is
            _record_correction_event(
                db, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
                domain_term_id=pending.get("domain_term_id"), raw_value=pending.get("raw_value", ""),
                candidate_value=pending.get("candidate_value"), correction_method=pending.get("correction_method"),
                semantic_confidence=pending.get("semantic_confidence"), sequence_index=sequence_index,
                customer_confirmed=False, accepted_term=None,
            )
        new_state["pending_confirmation"] = None

    # 2. Fold every field extracted this turn (including a just-resolved
    # correction's new value) — running each domain-matched one through the
    # confirmation decision table. At most one field can be pending
    # confirmation at a time; a second one this same turn is simply left
    # unwritten (still "missing") and resurfaces on a later turn.
    new_pending: dict | None = None
    for key, value in extraction.extracted_fields.items():
        field_extraction: FieldExtraction | None = extraction.field_extractions.get(key)
        if field_extraction is not None and field_extraction.criticality is not None:
            needs_confirmation = _requires_confirmation(
                conversation_policy.confirmation_behavior,
                criticality=field_extraction.criticality,
                semantic_confidence=field_extraction.semantic_confidence,
            )
            if needs_confirmation:
                if new_pending is None:
                    new_pending = {
                        "field": key,
                        "raw_value": field_extraction.raw_value,
                        "candidate_value": field_extraction.candidate_value or field_extraction.raw_value,
                        "semantic_confidence": field_extraction.semantic_confidence,
                        "domain_term_id": str(field_extraction.domain_term_id) if field_extraction.domain_term_id else None,
                        "correction_method": field_extraction.correction_method,
                    }
                continue  # not written to known_fields yet — correctly stays "missing" until resolved
            accepted_value = field_extraction.candidate_value or value
            known_fields[key] = accepted_value
            field_confidence[key] = extraction.field_confidence.get(key, field_extraction.confidence)
            if field_extraction.candidate_value is not None:
                _record_correction_event(
                    db, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
                    domain_term_id=field_extraction.domain_term_id, raw_value=field_extraction.raw_value,
                    candidate_value=field_extraction.candidate_value, correction_method=field_extraction.correction_method,
                    semantic_confidence=field_extraction.semantic_confidence, sequence_index=sequence_index,
                    customer_confirmed=None, accepted_term=accepted_value,
                )
        else:
            known_fields[key] = value
            field_confidence[key] = extraction.field_confidence.get(key, 0.75)

    if new_pending is not None:
        new_state["pending_confirmation"] = new_pending

    for key in extraction.uncertain_fields:
        uncertain.add(key)

    if not new_state.get("live_real_call") and getattr(extraction, "appointment_confirmed", False):
        known_fields.setdefault("reason_for_visit", new_state.get("service_name") or "General Consultation")
        known_fields.setdefault("preferred_date", "Tomorrow")
        known_fields.setdefault("preferred_time", "11:00 AM")
        field_confidence.setdefault("reason_for_visit", 0.95)
        field_confidence.setdefault("preferred_date", 0.95)
        field_confidence.setdefault("preferred_time", 0.95)

    new_state["known_fields"] = known_fields
    new_state["field_confidence"] = field_confidence
    new_state["uncertain_fields"] = sorted(uncertain)
    new_state["missing_fields"] = [f for f in objectives.all_field_keys(new_state.get("objective", "")) if f not in known_fields]
    new_state["intent"] = extraction.turn_intent
    new_state["sentiment"] = extraction.sentiment

    if extraction.do_not_call:
        new_state["do_not_call"] = True
    if extraction.wrong_number:
        new_state["wrong_number"] = True
    if extraction.wants_human:
        new_state["customer_requested_human"] = True

    t0 = time.perf_counter()
    decision = planner.decide(extraction=extraction, state=new_state, conversation_policy=conversation_policy, now=now)
    if live or callback:
        from jkr_conversation.appointment_confirmation import guard_live_booking
        from jkr_conversation.sales_flow import guard_sales
        if listening and decision.action != "SAFETY_STOP" and decision.reason not in {"max_turns_reached", "max_duration_reached"}:
            decision = PlannerDecision(action="DEFER_QUESTION", reason=listening.topic, answer_question_first=True)
        elif callback and decision.action != "SAFETY_STOP" and decision.reason not in {"max_turns_reached", "max_duration_reached"}:
            new_state["callback_requested"] = True
            new_state["customer_requested_human"] = True
            decision = PlannerDecision(action="HUMAN_HANDOFF", reason="callback_requested")
        elif (extraction.wants_human and not conversation_policy.human_transfer_enabled
              and decision.action != "SAFETY_STOP" and decision.reason not in {"max_turns_reached", "max_duration_reached"}):
            decision = PlannerDecision(action="HUMAN_HANDOFF", reason="handoff_unavailable")
        elif (finish or goodbye) and decision.action not in {"SAFETY_STOP", "HUMAN_HANDOFF"} and decision.reason not in {"max_turns_reached", "max_duration_reached"}:
            decision = PlannerDecision(action="COMPLETE_OBJECTIVE", reason="appointment_declined")
        elif (no_more and decision.action not in {"SAFETY_STOP", "HUMAN_HANDOFF"}
                and decision.reason not in {"max_turns_reached", "max_duration_reached"}
                and not closing_check):
            new_state["asked_to_finish"] = True
            decision = PlannerDecision(action="ASK_FIELD", reason="check_before_closing")
        else:
            decision = guard_sales(decision, state=new_state, extraction=extraction, utterance="yes" if permission_given else answer)
        if decision.reason == "sales_date":
            known_fields = dict(new_state["known_fields"])
            field_confidence = dict(new_state["field_confidence"])
        if not listening and not decision.reason.startswith("sales_") and decision.reason not in {"check_before_closing", "appointment_declined"}:
            decision = guard_live_booking(
                decision, state=new_state, extraction=extraction, utterance=customer_utterance, now=now,
            )
            if decision.reason in {"confirm_appointment_slot", "appointment_slot_confirmed"} and check_availability is not None:
                slot_iso = new_state.get("pending_slot_iso")
                if slot_iso:
                    slot = datetime.fromisoformat(slot_iso)
                else:
                    from jkr_db.confirmed_slot import parse_confirmed_slot
                    slot = parse_confirmed_slot(
                        known_fields["preferred_date"], known_fields["preferred_time"],
                        timezone=new_state.get("timezone") or "Asia/Kolkata", now=now,
                    )
                available = await check_availability(slot)
                if available is False:
                    new_state.pop("pending_slot_iso", None)
                    new_state.pop("pending_appointment_slot", None)
                    known_fields.pop("preferred_time", None)
                    field_confidence.pop("preferred_time", None)
                    if "preferred_time" not in new_state["missing_fields"]:
                        new_state["missing_fields"].append("preferred_time")
                    decision = replace(decision, action="ASK_FIELD", reason="appointment_slot_unavailable", target_field="preferred_time")
                    # One bounded calendar look-up for an adjacent same-day slot.
                    # Never carry consent from the unavailable time to its replacement.
                    alternative = slot + timedelta(minutes=30)
                    if (new_state.get("sales_stage") == "booking" and alternative.date() == slot.date()
                            and alternative.utcoffset() == alternative.replace(fold=1).utcoffset()
                            and await check_availability(alternative) is True):
                        clock = alternative.strftime("%I:%M %p").lstrip("0")
                        known_fields["preferred_time"] = clock
                        new_state["missing_fields"].remove("preferred_time")
                        new_state["pending_slot_iso"] = alternative.isoformat()
                        new_state["pending_appointment_slot"] = [known_fields["preferred_date"], clock]
                        decision = replace(decision, reason="offer_alternative_slot", target_field=None)
                elif available is None:
                    # Unknown/unverified availability must never be promised or booked.
                    new_state.pop("pending_slot_iso", None)
                    new_state.pop("pending_appointment_slot", None)
                    decision = PlannerDecision(action="DEFER_QUESTION", reason="appointment_availability_unverified")
    if (decision.reason == "sales_wait_interest" and not decision.answer_question_first
            and not extraction.objection and (new_state.get("last_turn_debug") or {}).get("planner_reason")
            in {"sales_interest", "sales_wait_interest"}):
        # Do not repeat the interest gate when the previous turn already asked it.
        new_state["asked_to_finish"] = True
        decision = PlannerDecision(action="ASK_FIELD", reason="check_before_closing")
    if (scheduling and acknowledgment and decision.action == "ASK_FIELD"
            and decision.target_field in {"preferred_date", "preferred_time"}
            and decision.reason in {"missing_required_field", "missing_appointment_slot"}):
        previous = (new_state.get("last_turn_debug") or {}).get("planner_reason")
        if previous != "clarify_appointment_detail":
            decision = replace(decision, reason="clarify_appointment_detail")
    if decision.action == "HUMAN_HANDOFF" and inbound and not can_offer:
        business_answer = boundary = business_scope.no_callback(new_state)
        new_state.pop("callback_requested", None)
        new_state.pop("customer_requested_human", None)
        decision = PlannerDecision(action="DEFER_QUESTION", reason="callback_disabled", answer_question_first=True)
    if boundary and decision.answer_question_first:
        if boundary.topic == "staff_change" and can_offer and conversation_policy.max_response_sentences >= 2:
            new_state["staff_change_offer"] = customer_utterance[:300]
        new_state.pop("pending_slot_iso", None)
        new_state.pop("pending_appointment_slot", None)
        decision = PlannerDecision(action="DEFER_QUESTION", reason=boundary.topic, answer_question_first=True)
    elif decision.reason == "sales_interest" and (intro := business_answers.overview(new_state, now)):
        business_answer = business_answers.BusinessAnswer("services", intro, "overview")
    elif business_answer and decision.answer_question_first:
        # A branch answer or fee enquiry cannot authorize the pending appointment.
        new_state.pop("pending_appointment_slot", None)
        new_state.pop("pending_slot_iso", None)
        decision = PlannerDecision(action="DEFER_QUESTION", reason="business_profile_answer", answer_question_first=True)
    else:
        business_answer = None
    latency_ms["planning"] = int((time.perf_counter() - t0) * 1000)

    rag_chunks: list = []
    if decision.rag_query:
        matches, rag_above_threshold, rag_timing = await rag.search_knowledge_with_timing(
            db, workspace_id=workspace_id, query=decision.rag_query, agent_id=agent_id, call_session_id=call_session_id
        )
        # Search returns candidates for diagnostics. Only relevant evidence
        # may reach the generator or the deterministic spoken fallback.
        if rag_above_threshold:
            rag_chunks = [match for match in matches if match.distance <= rag.RETRIEVAL_DISTANCE_THRESHOLD]
        # P3.5 §6: fine-grained breakdown, not one opaque "rag" number — a
        # direct provider probe (docs/CONVERSATION_ENGINE_LATENCY_AUDIT.md
        # §3) showed the embedding call, not pgvector, dominates this.
        latency_ms["rag_embedding"] = rag_timing.embedding_ms
        latency_ms["rag_vector_search"] = rag_timing.vector_search_ms
        latency_ms["rag"] = rag_timing.total_ms

    # Give the caller an answer before any closing or external action.
    if (
        decision.action == "COMPLETE_OBJECTIVE"
        and decision.answer_question_first
        and not getattr(extraction, "appointment_confirmed", False)
        and decision.reason != "already_completed"
    ):
        reason = "answer_question_before_close" if rag_chunks else "unanswered_question_before_close"
        decision = replace(decision, action="DEFER_QUESTION", reason=reason)

    if decision.reason == "appointment_declined":
        new_state.pop("pending_slot_iso", None)
        new_state.pop("pending_appointment_slot", None)

    # --- translate the decision into state transitions --------------------
    field_ask_counts = dict(new_state.get("field_ask_counts", {}))
    if (
        not (scheduling and acknowledgment)
        and decision.action in ("ASK_FIELD", "CLARIFY", "CONFIRM_FIELD")
        and decision.target_field
        and not decision.answer_question_first
    ):
        field_ask_counts[decision.target_field] = field_ask_counts.get(decision.target_field, 0) + 1
    new_state["field_ask_counts"] = field_ask_counts

    if decision.action == "SAFETY_STOP":
        new_state["awaiting_field"] = None
        new_state["objective_status"] = "do_not_call" if extraction.do_not_call else "wrong_number"
        new_state["next_best_action"] = "add_do_not_call" if extraction.do_not_call else "end_wrong_number_call"
        new_state["risk_flags"] = sorted(set(new_state.get("risk_flags", [])) | {decision.reason})
    elif decision.action == "HUMAN_HANDOFF":
        new_state["awaiting_field"] = None
        new_state["objective_status"] = "needs_human"
        new_state["next_best_action"] = "human_handoff"
    elif decision.action == "HANDLE_OBJECTION":
        new_state["awaiting_field"] = None
        new_state["appointment_readiness"] = "OBJECTION"
        new_state["next_best_action"] = "handle_objection"
        if extraction.objection:
            active_objs = list(new_state.get("active_objections", []))
            for obj in extraction.objection.split(","):
                o = obj.strip()
                if o and o not in active_objs:
                    active_objs.append(o)
            new_state["active_objections"] = active_objs
    elif decision.action == "CLARIFY":
        new_state["awaiting_field"] = decision.target_field
        new_state["next_best_action"] = "clarify"
    elif decision.action == "CONFIRM_FIELD":
        new_state["awaiting_field"] = decision.target_field
        new_state["next_best_action"] = "confirm_field"
    elif decision.action == "ASK_FIELD":
        new_state["awaiting_field"] = decision.target_field
        new_state["asked_count"] = new_state.get("asked_count", 0) + 1
        new_state["next_best_action"] = "ask_question"
        if new_state.get("appointment_readiness") in ("DISCOVERY", "VALUE_ESTABLISHED"):
            new_state["appointment_readiness"] = "APPOINTMENT_PENDING"
    elif decision.action == "DEFER_QUESTION":
        if decision.reason != "business_redirect" and not listening:
            new_state["awaiting_field"] = None
        new_state["next_best_action"] = "defer_question"
    elif decision.action == "COMPLETE_OBJECTIVE":
        new_state["awaiting_field"] = None
        if decision.reason in {"appointment_declined", "sales_declined"}:
            new_state["objective_status"] = "not_interested"
        elif new_state.get("live_real_call") and new_state.get("objective") == "book_appointment" and decision.reason not in {"appointment_slot_confirmed", "already_completed"}:
            new_state["objective_status"] = "needs_human"
        else:
            new_state["objective_status"] = "completed"
        if not new_state.get("live_real_call") or decision.reason == "appointment_slot_confirmed":
            new_state["appointment_readiness"] = "APPOINTMENT_CONFIRMED"
        if new_state.get("live_real_call") and decision.reason == "appointment_slot_confirmed":
            # Signal caller that book_appointment tool receipt is still required before telling the user it succeeded.
            new_state["booking_pending_tool_receipt"] = True
        new_state["next_best_action"] = "close_conversation"

    # Ask-cap exhaustion safety net: a pending confirmation still unresolved
    # by the time the planner has moved on to something other than
    # CONFIRM_FIELD for it only happens because its ask-cap is exhausted
    # (see planner.py's step 3b) — accept it at its raw value rather than
    # leaving it stuck forever. Same "ask twice, then accept what was
    # literally said" philosophy as the ask-cap everywhere else.
    if new_state.get("pending_confirmation") and decision.action != "CONFIRM_FIELD" and not decision.answer_question_first:
        stuck = new_state["pending_confirmation"]
        known_fields[stuck["field"]] = stuck.get("raw_value")
        field_confidence[stuck["field"]] = 0.5
        new_state["known_fields"] = known_fields
        new_state["field_confidence"] = field_confidence
        new_state["missing_fields"] = [f for f in objectives.all_field_keys(new_state.get("objective", "")) if f not in known_fields]
        new_state["pending_confirmation"] = None

    t0 = time.perf_counter()
    new_state.pop("requested_map_branch", None)
    if business_answer and business_answer.source:
        new_state["last_business_topic"] = business_answer.topic
    if (business_answer and business_answer.source == "branches.address"
            and business_answers.requests_map(customer_utterance) and live):
        new_state["requested_map_branch"] = new_state.get("selected_branch")
    raw_reply = business_answer.text if business_answer else await prompt_builder.generate(
        decision=decision, extraction=extraction, state=new_state, rag_chunks=rag_chunks,
        profile_context=business_answers.approved_context(new_state, customer_utterance, now),
        conversation_policy=conversation_policy, business_identity=business_identity,
        language=new_state.get("language", "en-IN"), recent_turns=recent_turns, llm_client=client,
        engine_mode=engine_mode, customer_utterance=customer_utterance, response_mode=response_mode,
        on_speakable_chunk=on_speakable_chunk, latency_sink=latency_ms, cancellation_token=cancellation_token,
        recent_interrupt_count=recent_interrupt_count,
    )
    if (live and booking_context and business_answer and business_answer.source == "branches.address"
            and not new_state.get("requested_map_branch") and not new_state.get("pending_confirmation")
            and not known_fields.get("preferred_time") and not known_fields.get("preferred_date")
            and not new_state.get("address_followup_used") and not new_state.get("ambiguous_clock")):
        from jkr_conversation.business_answers import appointment_followup

        raw_reply += " " + appointment_followup(new_state)
        new_state["asked_slot_after_address"] = True
        new_state["address_followup_used"] = True
    if not business_answer:
        latency_ms["generation"] = int((time.perf_counter() - t0) * 1000)

    # For free LLM generation, the model naturally contextualizes and acknowledges the customer.
    # Mechanical canned acknowledgement prepending is only applied when using canned fallbacks.
    fallback_candidate = prompt_builder._fallback_text(
        decision=decision, extraction=extraction, state=new_state, rag_chunks=rag_chunks,
        objective=objectives.get_objective(new_state.get("objective", objectives.DEFAULT_OBJECTIVE_ID)),
        language=new_state.get("language", "en-IN"),
    )
    prepend_ack = (raw_reply == fallback_candidate) and (decision.action in ("ASK_FIELD", "CLARIFY", "CONFIRM_FIELD"))
    # Seeded from new_state (persisted on CallSession.state, reloaded fresh
    # every turn by both call sites — see state.py/session_registry.py) so
    # the "don't repeat the last acknowledgement" rotation survives across
    # turns of the SAME call, not just within one SpokenResponseFormatter
    # instance. Previously this constructor never carried it over, so a
    # fresh instance every turn reset _last_acknowledgement to None each
    # time — pick_acknowledgement() then deterministically picked the same
    # (first) pool entry on every ASK_FIELD/CLARIFY/CONFIRM_FIELD turn of a
    # call (spec: "సరే అండి" / "Sure." repeating verbatim). Call-scoped, not
    # global — new_state is this call's own dict, never shared with another
    # call's state. See docs/STAGE2_REAL_CALL_FIXES.md Fix 2.
    fmt = formatter.SpokenResponseFormatter(
        language=new_state.get("language", "en-IN"), max_sentences=conversation_policy.max_response_sentences,
        _last_acknowledgement=new_state.get("last_acknowledgement"),
    )
    if goodbye and (new_state.get("tool_results") or {}).get("book_appointment"):
        raw_reply = {
            "te-IN": "ధన్యవాదాలు అండి, ఉంటాను.", "te-en-IN": "థాంక్స్ అండి, ఉంటాను.",
            "hi-IN": "धन्यवाद, आपका दिन अच्छा रहे।", "hi-en-IN": "थैंक्स, आपका दिन अच्छा रहे।",
        }.get(new_state.get("language"), "Thank you, have a good day!")
        prepend_ack = False
    formatted = fmt.format(raw_reply, prepend_acknowledgement=prepend_ack)
    if formatted.acknowledgement_used is not None:
        new_state["last_acknowledgement"] = formatted.acknowledgement_used

    tool_calls: list[ToolCallRequest] = []
    if decision.action == "HUMAN_HANDOFF" and live:
        new_state["handoff_attempted"] = True
    if decision.action == "HUMAN_HANDOFF" and can_offer:
        # Avoid emitting duplicate handoff requests once a callback receipt already succeeded.
        existing_handoff = (new_state.get("tool_results") or {}).get("create_human_callback")
        if not existing_handoff or (callback and not inbound):
            # The handoff is a pending staff request. The requested window is
            # preserved verbatim, never parsed as an appointment or a target phone.
            packet = {"known_fields": known_fields, "last_customer_utterance": customer_utterance}
            if callback:
                packet = {"callback_request": customer_utterance, "timezone": new_state.get("timezone")}
                if inbound and staff_request:
                    packet["requires_staff_verification"] = staff_request
            tool_calls.append(
                ToolCallRequest(
                    tool_name="create_human_callback",
                    tool_input={"reason": "customer_requested", "packet": packet},
                    idempotency_suffix="human_handoff",
                )
            )
    elif decision.action == "COMPLETE_OBJECTIVE":
        objective = objectives.get_objective(new_state.get("objective", objectives.DEFAULT_OBJECTIVE_ID))
        tool_name = objective.tool_on_completion
        if not new_state.get("live_real_call") and not tool_name and (
            new_state.get("appointment_readiness") == "APPOINTMENT_CONFIRMED"
            or "preferred_date" in known_fields
            or "preferred_time" in known_fields
        ):
            tool_name = "book_appointment"
        if new_state.get("live_real_call") and tool_name == "book_appointment" and decision.reason != "appointment_slot_confirmed":
            tool_name = None
        if tool_name == "book_appointment" and not new_state.get("live_real_call"):
            if "reason_for_visit" not in known_fields:
                known_fields["reason_for_visit"] = "Confirmed Consultation"
            if "preferred_date" not in known_fields:
                known_fields["preferred_date"] = "tomorrow"
            if "preferred_time" not in known_fields:
                known_fields["preferred_time"] = "11:00 AM"
        if tool_name and known_fields:
            tool_calls.append(
                ToolCallRequest(tool_name=tool_name, tool_input={**known_fields, **({"require_exact_slot": True} if new_state.get("live_real_call") and tool_name == "book_appointment" else {})}, idempotency_suffix=tool_name)
            )

    call_should_end = decision.action in _TERMINAL_ACTIONS
    end_reason = _END_REASON_BY_PLANNER_REASON.get(decision.reason) if call_should_end else None

    new_state["last_turn_debug"] = {
        "planner_action": decision.action,
        "planner_reason": decision.reason,
        "detected_question": extraction.detected_question,
        "rag_query": decision.rag_query,
        "rag_hit": bool(rag_chunks),
        "is_mock": extraction.is_mock,
        "confirmation_response": extraction.confirmation_response,
        # P3.5 §72 observability: "deterministic" (FastTurnRouter),
        # "mock"/"llm" (extractor.py), further qualified by whether RAG ran
        # and whether generation used the canned fast-response path — see
        # docs/P3_5_CONVERSATION_ENGINE_RESULTS.md for the turn_path
        # distribution this enables measuring.
        "turn_path": extraction.turn_path,
        "rag_ran": bool(decision.rag_query),
        "business_source": business_answer.source if business_answer else None,
    }

    return ConversationTurnResult(
        reply_text=formatted.text,
        formatted=formatted,
        state=new_state,
        planner_action=decision.action,
        planner_reason=decision.reason,
        extraction=extraction,
        rag_chunks=rag_chunks,
        call_should_end=call_should_end,
        end_reason=end_reason,
        tool_calls_requested=tool_calls,
        latency_ms=latency_ms,
    )

