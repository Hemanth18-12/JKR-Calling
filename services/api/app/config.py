from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchored to the repo root, not left as a bare relative ".env" — pydantic-
# settings resolves a relative env_file against the process's current
# working directory, not this file's location. Every documented native
# startup command (`cd services/api && uv run ... uvicorn ...`) runs with
# CWD=services/api, where no .env file exists, so the relative form
# silently loads nothing and every setting falls back to its hardcoded
# default (enable_live_calls=False, etc.) — a real bug that shipped
# earlier, confirmed by loading Settings() from services/api and observing
# enable_live_calls come back False despite the root .env saying true.
# Docker Compose is unaffected either way (it injects real env vars via its
# own `env_file: .env` directive, which always outranks this field), and
# pytest's CWD is already the repo root, so this only changes behavior for
# the native-startup case it fixes.
def _strip_env_value(value: str) -> str:
    """Strip whitespace and matching outer quotes copied from dashboard env vars."""
    cleaned = value.strip()
    if len(cleaned) > 1 and cleaned[0] in ("'", '"') and cleaned[-1] == cleaned[0]:
        cleaned = cleaned[1:-1].strip()
    return cleaned


_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_REPO_ROOT / ".env"), extra="ignore")

    app_env: str = "local"
    app_base_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    cors_allowed_origins: str = ""
    voice_worker_base_url: str = "http://127.0.0.1:8100"
    auto_start_voice_worker: bool = False

    database_url: str = "postgresql+asyncpg://jkr_app:jkr_app_local_dev@localhost:55432/jkr_ai_calling"
    redis_url: str = "redis://localhost:16379/0"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = "jkr_minio"
    s3_secret_access_key: str = "jkr_minio_local_dev"
    s3_bucket_recordings: str = "jkr-recordings"
    s3_bucket_documents: str = "jkr-documents"
    s3_bucket_exports: str = "jkr-exports"
    s3_region: str = "ap-south-1"
    s3_force_path_style: bool = True

    session_secret: str = "change_me_dev_only_session_secret"
    csrf_secret: str = "change_me_dev_only_csrf_secret"
    credentials_encryption_key: str = "change_me_dev_only_fernet_key_44_bytes_base64"
    internal_service_token: str = "change_me_dev_only_service_to_service_token"

    firebase_project_id: str = Field(
        default="jkr-calling-d62f9",
        validation_alias=AliasChoices("FIREBASE_PROJECT_ID", "firebase_project_id"),
    )

    # Optional Calendar/Sheets OAuth, deliberately independent of Firebase login.
    google_client_id: str = Field(
        default="", validation_alias=AliasChoices("GOOGLE_INTEGRATIONS_CLIENT_ID", "GOOGLE_CLIENT_ID", "google_client_id"),
    )
    google_client_secret: str = Field(
        default="", validation_alias=AliasChoices("GOOGLE_INTEGRATIONS_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET", "google_client_secret"),
    )

    enable_live_calls: bool = False
    authorized_test_numbers: str = ""
    testlab_verified_numbers_enabled: bool = False
    testlab_otp_secret: str = ""
    testlab_sms_service_sid: str = ""
    testlab_sms_regions: str = ""  # comma-separated ISO country codes, deny by default

    # --- Live real-call test path (app/modules/live_call) — additive, off by
    # default; see docs comment in .env.example. ---
    public_webhook_base_url: str = ""  # e.g. an ngrok https URL; falls back to api_base_url
    llm_provider_default: str = "mock"
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY", "OPENAI_KEY", "openai_api_key"),
    )
    telephony_provider_default: str = "mock"
    twilio_account_sid: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_ACCOUNT_SID", "TWILIO_SID", "ACCOUNT_SID", "twilio_account_sid"),
    )
    twilio_auth_token: str = Field(
        default="",
        validation_alias=AliasChoices("TWILIO_AUTH_TOKEN", "TWILIO_TOKEN", "AUTH_TOKEN", "twilio_auth_token"),
    )
    twilio_from_number: str = Field(
        default="",
        validation_alias=AliasChoices(
            "TWILIO_FROM_NUMBER", "TWILIO_PHONE_NUMBER", "TWILIO_NUMBER", "TWILIO_PHONE", "FROM_NUMBER", "twilio_from_number"
        ),
    )
    appointment_whatsapp_enabled: bool = False

    # WhatsApp Admin Approval Alerts
    admin_notify_whatsapp: str = Field(
        default="+918019101606",
        validation_alias=AliasChoices("ADMIN_NOTIFY_WHATSAPP", "admin_notify_whatsapp"),
    )
    whatsapp_provider: str = Field(
        default="twilio",  # "twilio" | "meta" | "mock"
        validation_alias=AliasChoices("WHATSAPP_PROVIDER", "whatsapp_provider"),
    )
    whatsapp_webhook_secret: str = Field(
        default="",
        validation_alias=AliasChoices("WHATSAPP_WEBHOOK_SECRET", "whatsapp_webhook_secret"),
    )
    twilio_whatsapp_from: str = Field(
        default="",  # e.g. "whatsapp:+14155238886" (Twilio Sandbox) or Twilio approved sender
        validation_alias=AliasChoices("TWILIO_WHATSAPP_FROM", "twilio_whatsapp_from"),
    )
    meta_whatsapp_phone_number_id: str = Field(
        default="",
        validation_alias=AliasChoices("META_WHATSAPP_PHONE_NUMBER_ID", "meta_whatsapp_phone_number_id"),
    )
    meta_whatsapp_access_token: str = Field(
        default="",
        validation_alias=AliasChoices("META_WHATSAPP_ACCESS_TOKEN", "meta_whatsapp_access_token"),
    )
    meta_whatsapp_verify_token: str = Field(
        default="",
        validation_alias=AliasChoices("META_WHATSAPP_VERIFY_TOKEN", "meta_whatsapp_verify_token"),
    )
    meta_whatsapp_business_account_id: str = Field(
        default="",
        validation_alias=AliasChoices("META_WHATSAPP_BUSINESS_ACCOUNT_ID", "meta_whatsapp_business_account_id"),
    )
    sarvam_tts_api_key: str = ""
    sarvam_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_API_KEY", "SARVAM_KEY", "sarvam_api_key"),
    )
    sarvam_tts_model: str = Field(
        default="bulbul:v3",
        validation_alias=AliasChoices("SARVAM_TTS_MODEL", "sarvam_tts_model"),
    )
    sarvam_stt_model: str = Field(
        default="saaras:v4",
        validation_alias=AliasChoices("SARVAM_STT_MODEL", "sarvam_stt_model"),
    )
    cartesia_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("CARTESIA_API_KEY", "cartesia_api_key"),
    )
    cartesia_model: str = Field(
        default="sonic-3.6",
        validation_alias=AliasChoices("CARTESIA_MODEL", "cartesia_model"),
    )
    cartesia_voice_id: str = Field(
        default="db6b0ed5-d5d3-463d-ae85-518a07d3c2b4",
        validation_alias=AliasChoices("CARTESIA_VOICE_ID", "cartesia_voice_id"),
    )
    inworld_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("INWORLD_API_KEY", "inworld_api_key"),
    )
    inworld_tts_model: str = Field(
        default="inworld-tts-2-flash",
        validation_alias=AliasChoices("INWORLD_TTS_MODEL", "inworld_tts_model"),
    )
    inworld_tts_voice_id: str = Field(
        default="Riya",
        validation_alias=AliasChoices("INWORLD_TTS_VOICE_ID", "inworld_tts_voice_id"),
    )
    inworld_stt_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("INWORLD_STT_ENABLED", "inworld_stt_enabled"),
    )
    inworld_stt_model: str = Field(
        default="inworld/inworld-stt-1.5",
        validation_alias=AliasChoices("INWORLD_STT_MODEL", "inworld_stt_model"),
    )
    inworld_llm_model: str = Field(
        default="inworld/models/gemma-4-26b-a4b-it",
        validation_alias=AliasChoices("INWORLD_LLM_MODEL", "inworld_llm_model"),
    )
    inworld_llm_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("INWORLD_LLM_ENABLED", "inworld_llm_enabled"),
    )
    tts_provider: str = Field(
        default="cartesia",
        validation_alias=AliasChoices("TTS_PROVIDER", "TTS_PROVIDER_DEFAULT", "tts_provider"),
    )
    stt_provider_order: str = Field(
        default="sarvam,groq,openai,inworld",
        validation_alias=AliasChoices("STT_PROVIDER_ORDER", "stt_provider_order"),
    )
    tts_provider_order: str = Field(
        default="sarvam,cartesia,inworld,openai",
        validation_alias=AliasChoices("TTS_PROVIDER_ORDER", "tts_provider_order"),
    )
    llm_provider_order: str = Field(
        default="groq,openai,inworld",
        validation_alias=AliasChoices("LLM_PROVIDER_ORDER", "llm_provider_order"),
    )
    dograh_api_url: str = Field(
        default="",
        validation_alias=AliasChoices("DOGRAH_API_URL", "dograh_api_url"),
    )
    dograh_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("DOGRAH_API_KEY", "dograh_api_key"),
    )

    # --- P3.5: ConversationEngine latency optimization ---
    # "legacy" (default, per spec §7's own recommendation) is byte-identical
    # to pre-P3.5 behavior — jkr_conversation.engine.process_turn() never
    # even calls fast_router when this is the value in effect. "fast"
    # enables the deterministic FastTurnRouter and the canned-response fast
    # path for safe ASK_FIELD/CLARIFY/CONFIRM_FIELD/DEFER_QUESTION turns —
    # see docs/P3_5_CONVERSATION_ENGINE_RESULTS.md.
    conversation_engine_mode: str = "legacy"  # "legacy" | "fast"

    # --- P2: Media Streams transport (docs/TWILIO_MEDIA_STREAMS.md) ---
    # "record" (default, unchanged existing behavior) keeps every real call
    # on the already-proven <Record>-based path in live_call/service.py.
    # "media_stream" routes new calls onto the persistent bidirectional
    # WebSocket transport instead — opt-in per environment until it has
    # real-call parity, never silently switched.
    twilio_voice_transport: str = "record"  # "record" | "media_stream"
    # What to do if TWILIO_VOICE_TRANSPORT=media_stream but the WebSocket
    # never gets a valid Twilio `start` event within the connect timeout —
    # "fail" ends the call with a clear error (the safe default: a silent,
    # undebuggable mid-call transport switch is worse than a failed call);
    # "fallback_record" is opt-in for environments that would rather
    # degrade than fail outright.
    twilio_media_stream_failure_policy: str = "fail"  # "fail" | "fallback_record"
    voice_media_debug: bool = False  # verbose per-frame logging (never raw audio) — see transport/events.py

    # --- P3: streaming STT (docs/SARVAM_STREAMING_STT_CONTRACT.md) ---
    # "batch" (default) keeps transitional_bridge.py's per-turn REST STT
    # call — unchanged existing behavior. "streaming" only has any effect
    # when TWILIO_VOICE_TRANSPORT=media_stream (streaming STT needs a
    # persistent audio connection that <Record> mode doesn't have); with
    # transport=record it's silently ignored — see effective_stt_mode.
    # Batch fallback endpointing: a staging deployment may tune this without changing code.
    twilio_inbound_routes: str = "[]"
    shared_reception_enabled: bool = False
    voice_greeting_cache_enabled: bool = False
    voice_short_turns_enabled: bool = False
    sarvam_realtime_v4_enabled: bool = False
    groq_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("GROQ_API_KEY", "groq_api_key"),
    )
    groq_stt_fallback_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("GROQ_STT_FALLBACK_ENABLED", "groq_stt_fallback_enabled"),
    )
    groq_stt_model: str = Field(
        default="whisper-large-v3-turbo",
        validation_alias=AliasChoices("GROQ_STT_MODEL", "groq_stt_model"),
    )
    groq_llm_model: str = Field(
        default="openai/gpt-oss-20b",
        validation_alias=AliasChoices("GROQ_LLM_MODEL", "GROQ_STREAMING_MODEL", "groq_llm_model"),
    )
    groq_fallback_llm_model: str = Field(
        default="openai/gpt-oss-120b",
        validation_alias=AliasChoices("GROQ_FALLBACK_LLM_MODEL", "groq_fallback_llm_model"),
    )
    groq_streaming_llm_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("GROQ_STREAMING_LLM_ENABLED", "groq_streaming_llm_enabled"),
    )
    batch_turn_silence_seconds: float = Field(default=2.0, ge=0.5, le=4.0)
    stt_mode: str = "batch"  # "batch" | "streaming"
    # What to do if the persistent Sarvam streaming connection fails to
    # connect at all, or drops mid-call and exhausts its bounded reconnect
    # attempts — "fail" ends the call (the safe default, same reasoning as
    # twilio_media_stream_failure_policy); "batch_next_turn" falls back to
    # the proven transitional_bridge.py turn-buffer path for the rest of
    # the call rather than dropping the customer entirely.
    stt_stream_failure_policy: str = "fail"  # "fail" | "batch_next_turn"

    @property
    def effective_stt_mode(self) -> str:
        """streaming STT has no meaning without a persistent audio
        transport — silently degrading to batch under <Record> mode is
        safer than a config combination nothing implements."""
        if self.stt_mode == "streaming" and self.twilio_voice_transport == "media_stream":
            return "streaming"
        return "batch"

    # --- P6: streaming TTS (docs/STREAMING_TTS_ARCHITECTURE.md) ---
    # "batch" (default) reproduces pre-P6 behavior exactly — one REST
    # SarvamTTS.synthesize() call on the complete reply text per turn,
    # unchanged. "streaming" opens a persistent Sarvam TTS WebSocket per
    # call and feeds it P5 SpeakableChunks (or a locally-chunked already-
    # known reply for canned/fast-path turns) so audio can start before
    # the whole utterance is synthesized. Only meaningful under
    # TWILIO_VOICE_TRANSPORT=media_stream — see effective_tts_mode.
    tts_mode: str = "batch"  # "batch" | "streaming"
    # Explicit opt-in emergency fallback: allows Record mode to speak via
    # Twilio <Say> (Google.te-IN-Standard-B / Polly.Aditi) when external TTS
    # providers fail. Off by default so broken providers fail closed pre-dial.
    twilio_say_fallback_enabled: bool = False
    # What to do when the streaming TTS connection fails mid-response —
    # "batch_fallback" (default) falls back to a single batch REST
    # synthesize() call on the same text IF no audio was sent yet for that
    # response (spec §71); if some audio already played, no automatic
    # replay is attempted either way (spec §72), regardless of this
    # setting. "fail" ends the call outright, matching every other
    # provider-failure policy's most conservative option.
    tts_stream_failure_policy: str = "batch_fallback"  # "batch_fallback" | "fail"

    @property
    def effective_tts_mode(self) -> str:
        """Same reasoning as effective_stt_mode: streaming TTS needs the
        persistent bidirectional WebSocket Media Streams provides — under
        TWILIO_VOICE_TRANSPORT=record there's no live connection to stream
        audio into, so silently stay on "batch" rather than accept a
        configuration combination nothing implements (spec §13)."""
        if self.tts_mode == "streaming" and self.twilio_voice_transport == "media_stream":
            return "streaming"
        return "batch"

    # --- P4: turn detection (docs/TURN_DETECTION_ARCHITECTURE.md) ---
    # "provider" (default) reproduces pre-P4 behavior exactly — an STT final
    # commits immediately, no TurnManager delay/coalescing/semantic gating.
    # "vad": local-VAD-silence-timing-driven commit, no semantic gating —
    # benchmark mode. "hybrid": the full signal-weighing design (VAD +
    # provider events + semantic completeness + adaptive delay) — the
    # likely production direction after benchmarking, never auto-enabled.
    turn_detection_mode: str = "provider"  # "provider" | "vad" | "hybrid"
    turn_profile: str = "balanced"  # "fast" | "balanced" | "patient" — informational under "provider"
    silero_onnx_path: str = ""
    local_vad_enabled: bool = False  # only meaningful under "vad"/"hybrid"; forwarding audio through EnergyVAD is skipped entirely otherwise

    @property
    def effective_turn_detection_mode(self) -> str:
        """Same reasoning as effective_stt_mode: turn detection modes other
        than "provider" only have meaning under streaming STT (they react
        to Sarvam's partial/final/speech events) — under STT_MODE=batch
        there is no persistent event stream for a TurnManager to consume,
        so silently stay on "provider" rather than accept a configuration
        combination nothing implements."""
        if self.turn_detection_mode in ("vad", "hybrid") and self.effective_stt_mode == "streaming":
            return self.turn_detection_mode
        return "provider"

    # --- P5: streaming LLM response generation (docs/STREAMING_LLM_ARCHITECTURE.md) ---
    # "complete" (default) is byte-identical to pre-P5 behavior —
    # prompt_builder.generate() always awaits llm_client.complete_text() and
    # returns the full response in one piece. "streaming" routes eligible
    # free-generation turns (never SAFETY_STOP/HUMAN_HANDOFF/
    # COMPLETE_OBJECTIVE/fast-path-eligible turns — those never call the LLM
    # at all, streaming or not) through StreamingResponseAssembler instead,
    # surfacing llm_ttft/llm_first_speakable_chunk/llm_full_generation into
    # the per-turn latency breakdown. TTS itself stays batch either way in
    # P5 — see docs/P5_STREAMING_LLM_RESULTS.md for what remains for P6.
    llm_response_mode: str = "complete"  # "complete" | "streaming"

    # --- P8: automatic barge-in (docs/BARGE_IN_ARCHITECTURE.md) ---
    # Defaults to False and MUST stay False until at least one authorized
    # real phone call has validated it (this phase's own explicit
    # instruction — automated tests cannot evaluate speaker echo, PSTN
    # noise, background TV, real "hmm" timing, or perceived Twilio clear
    # delay). Only has any effect at all when every prerequisite real-time
    # signal path is already active — see effective_barge_in_enabled.
    barge_in_enabled: bool = False
    # "low" | "balanced" | "high" — raw qualification-window/escalation
    # thresholds are deliberately not exposed as separate client-facing
    # settings (spec: "not raw thresholds exposed to normal clients"); see
    # turns/interruption_policy.py's _THRESHOLDS table. "high" must never be
    # the shipped default without real-call false-positive measurement.
    barge_in_sensitivity: str = "balanced"  # "low" | "balanced" | "high"
    # Spec — provider (LLM/TTS) cancellation must never hang the
    # interruption flow; a hung cancel still resolves the local state
    # transition on this timeout. See coordinator.py's
    # INTERRUPTION_CANCEL_TIMEOUT_SECONDS default (2000ms, same value).
    interruption_cancel_timeout_ms: int = 2000

    @property
    def effective_barge_in_enabled(self) -> bool:
        """Same cascading-gate reasoning as effective_stt_mode/
        effective_tts_mode/effective_turn_detection_mode: automatic
        barge-in has no meaning without a persistent audio connection,
        streamed TTS audio to actually interrupt, and real-time turn
        signals (VAD/provider speech events) to detect the interruption
        with — under any other combination there is nothing for it to
        orchestrate, so silently stay disabled rather than accept a
        configuration combination nothing implements."""
        if not self.barge_in_enabled:
            return False
        return (
            self.effective_stt_mode == "streaming"
            and self.effective_tts_mode == "streaming"
            and self.effective_turn_detection_mode in ("vad", "hybrid")
        )

    session_ttl_seconds: int = 60 * 60 * 24 * 14  # 14 days
    session_cookie_name: str = "jkr_session"

    default_workspace_daily_budget_paise: int = 500_000
    default_workspace_monthly_budget_paise: int = 10_000_000

    def parsed_provider_order(self, kind: str) -> tuple[str, ...]:
        """Parse, sanitize, and deduplicate a configured provider priority list."""
        defaults: dict[str, tuple[str, ...]] = {
            "stt": ("sarvam", "groq", "openai", "inworld"),
            "tts": ("sarvam", "cartesia", "inworld", "openai"),
            "llm": ("groq", "openai", "inworld"),
        }
        raw_by_kind: dict[str, str] = {
            "stt": self.stt_provider_order,
            "tts": self.tts_provider_order,
            "llm": self.llm_provider_order,
        }
        if kind not in defaults:
            raise ValueError(f"Unsupported provider order kind: {kind}")
        allowed = defaults[kind]
        raw = _strip_env_value(raw_by_kind[kind] or "")
        result: list[str] = []
        for token in raw.split(","):
            name = token.strip().casefold()
            if name in allowed and name not in result:
                result.append(name)
        return tuple(result) if result else allowed

    @property
    def is_local(self) -> bool:
        return self.app_env == "local"

    @property
    def authorized_test_numbers_list(self) -> list[str]:
        # Render dashboard values can include literal outer quotes copied from dotenv.
        value = _strip_env_value(self.authorized_test_numbers)
        return [n.strip() for n in value.split(",") if n.strip()]

    @property
    def authorized_test_numbers_valid(self) -> bool:
        numbers = self.authorized_test_numbers_list
        return bool(numbers) and all(re.fullmatch(r"\+[1-9][0-9]{6,14}", n) for n in numbers)

    def is_authorized_test_number(self, phone: str) -> bool:
        return self.authorized_test_numbers_valid and phone in self.authorized_test_numbers_list

    @property
    def effective_public_webhook_base_url(self) -> str:
        render_url = _strip_env_value(os.getenv("RENDER_EXTERNAL_URL") or os.getenv("RENDER_EXTERNAL_HOSTNAME") or "")
        if render_url and not render_url.startswith("http"):
            render_url = f"https://{render_url}"

        public_url = _strip_env_value(self.public_webhook_base_url)
        api_url = _strip_env_value(self.api_base_url)
        # If public_webhook_base_url is empty, or points to a stale localtunnel or localhost on Render:
        candidate = public_url or render_url or api_url
        if render_url and ("loca.lt" in candidate or "localhost" in candidate or "127.0.0.1" in candidate):
            return render_url.rstrip("/")
        return candidate.rstrip("/")

    @property
    def effective_media_stream_ws_base_url(self) -> str:
        """https://... -> wss://..., http://... -> ws://... (only the local
        dev case, never expected in a real Media Streams deployment — Twilio
        requires wss://). Twilio Media Streams requires a secure WebSocket
        for any real call; this only produces plain ws:// when
        PUBLIC_WEBHOOK_BASE_URL/API_BASE_URL itself is http://, which is a
        local-only configuration Twilio can never actually reach anyway."""
        base = self.effective_public_webhook_base_url.rstrip("/")
        if base.startswith("https://"):
            return "wss://" + base[len("https://") :]
        if base.startswith("http://"):
            return "ws://" + base[len("http://") :]
        return base


@lru_cache
def get_settings() -> Settings:
    import os
    s = Settings()
    if s.openai_api_key and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = s.openai_api_key
    return s
