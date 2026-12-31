import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from jkr_db.session import ping_database

from app.audit import audit_log_middleware
from app.config import get_settings
from app.modules.agents.router import router as agents_router
from app.modules.analytics.router import router as analytics_router
from app.modules.billing.router import router as billing_router
from app.modules.calls.router import router as calls_router
from app.modules.coins.router import admin_router as admin_coins_router, router as coins_router
from app.modules.campaigns.router import router as campaigns_router
from app.modules.compliance.router import router as compliance_router
from app.modules.contacts.router import router as contacts_router
from app.modules.experiments.router import router as experiments_router
from app.modules.identity.router import router as identity_router
from app.modules.integrations.router import router as integrations_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.live_call.router import router as live_call_router
from app.modules.live_call.transport.event_loop_lag import event_loop_lag_monitor
from app.modules.live_call.transport.twilio_media_stream import router as twilio_media_stream_router
from app.modules.operations.router import router as operations_router
from app.modules.providers.router import router as providers_router
from app.modules.tenancy.router import router as tenancy_router
from app.modules.tools.internal_router import router as internal_tools_router
from app.modules.tools.router import router as tools_router
from app.modules.widget.router import router as widget_router

logger = logging.getLogger("jkr_api.main")
settings = get_settings()


async def _async_startup_db_check() -> None:
    """Probes DB connectivity without blocking uvicorn from opening $PORT."""
    try:
        success, msg = await ping_database(timeout=15.0)
        if success:
            logger.info("[STARTUP] %s", msg)
        else:
            logger.warning("[STARTUP WARNING] API started with degraded database connectivity: %s", msg)
    except Exception as exc:
        logger.error("[STARTUP ERROR] Database ping failed during startup: %s", exc, exc_info=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.voice_worker_supervisor import ensure_voice_worker_running, stop_voice_worker

    # P7 §49 — process-wide, started once; see transport/event_loop_lag.py.
    event_loop_lag_monitor.start()

    # Startup DB health check — launched as a task so uvicorn binds to $PORT immediately
    asyncio.create_task(_async_startup_db_check())

    # Ensure voice-worker is running in background if on localhost/Render container
    asyncio.create_task(ensure_voice_worker_running(settings))

    workers = []
    if os.getenv("DEFER_CALL_CALENDAR_SYNC", "").lower() == "true":
        from app.modules.operations.calendar_worker import run as sync_calendar
        workers.append(asyncio.create_task(sync_calendar()))
    if settings.appointment_whatsapp_enabled:
        from app.modules.operations.whatsapp import run
        workers.append(asyncio.create_task(run(settings)))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        try:
            from jkr_conversation._shared_http import close_shared_http_client
            await close_shared_http_client()
        except Exception:
            pass
    event_loop_lag_monitor.stop()
    stop_voice_worker()


app = FastAPI(title="JKR AI Calling API", version="0.1.0", root_path="", lifespan=_lifespan)


@app.get("/")
async def root() -> dict:
    return {"status": "ok", "service": "jkr-api"}

cors_origins = [settings.app_base_url, "http://localhost:3000"]
if settings.cors_allowed_origins:
    cors_origins.extend([o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()])
cors_origin_regex = (
    r"https://jkr-calling(-[a-z0-9-]+)?\.vercel\.app|http://localhost:\d+"
    if settings.is_local
    else r"https://jkr-calling(-[a-z0-9-]+)?\.vercel\.app"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


app.middleware("http")(audit_log_middleware)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.status_code, "message": exc.detail, "details": {}}},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    from fastapi.encoders import jsonable_encoder

    errors = exc.errors()
    if "/live-call" in request.url.path:
        errors = [{k: item[k] for k in ("loc", "msg", "type") if k in item} for item in errors]
    if errors:
        first_err = errors[0]
        msg = str(first_err.get("msg", "Validation failed"))
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        field_loc = [str(x) for x in first_err.get("loc", []) if x not in ("body",)]
        field_name = ".".join(field_loc)
        message = f"{field_name}: {msg}" if field_name else msg
    else:
        message = "Validation failed"

    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": 422,
                "message": message,
                "details": {"fields": jsonable_encoder(errors)},
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if "/live-call" in request.url.path:
        # DB exceptions may include bound OTP digests or phone numbers.
        logger.error("Live call request failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=500, content={
            "error": {"code": 500, "message": "Test call service unavailable. Please retry later.", "details": {}}
        })
    logger.error("Unhandled exception processing %s %s (request_id=%s): %s", request.method, request.url.path, getattr(request.state, "request_id", None), exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": 500,
                "message": "An unexpected server error occurred.",
                "details": {"request_id": getattr(request.state, "request_id", None)},
            }
        },
    )


@app.get("/health")
@app.get("/api/v1/health")
async def health() -> dict:
    has_brevo = bool(os.getenv("BREVO_API_KEY"))
    has_resend = bool(os.getenv("RESEND_API_KEY"))
    provider = "brevo" if has_brevo else ("resend" if has_resend else "dev_fallback")
    from app.live_providers.tts_recovery import tts_circuit_status

    return {
        "status": "ok",
        "env": settings.app_env,
        "git_commit": os.getenv("RENDER_GIT_COMMIT"),
        "voice_pipeline_revision": "business-v3",
        "voice_transport": settings.twilio_voice_transport,
        "configured_tts_provider": settings.tts_provider,
        "email_provider": provider,
        "effective_stt_mode": settings.effective_stt_mode,
        "effective_tts_mode": settings.effective_tts_mode,
        "effective_turn_detection_mode": settings.effective_turn_detection_mode,
        "effective_barge_in_enabled": settings.effective_barge_in_enabled,
        "greeting_cache_enabled": settings.voice_greeting_cache_enabled,
        "short_turns_enabled": settings.voice_short_turns_enabled,
        "twilio_say_fallback_enabled": settings.twilio_say_fallback_enabled,
        "tts_circuits": tts_circuit_status(),
        "event_loop_lag_ms": event_loop_lag_monitor.current_lag_ms,
        "event_loop_max_lag_ms": event_loop_lag_monitor.max_lag_ms,
    }


@app.get("/health/db")
@app.get("/api/v1/health/db")
async def health_db() -> JSONResponse:
    """Dedicated database health check for monitoring only (not keep-alive)."""
    import time
    from jkr_db.session import get_database_pool_stats, get_engine
    from sqlalchemy import text

    pool_stats = get_database_pool_stats()
    start_time = time.perf_counter()

    try:
        engine = get_engine()
        async with asyncio.timeout(3.0):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return JSONResponse(
            status_code=200,
            content={
                "status": "healthy",
                "database": {
                    "connected": True,
                    "latency_ms": latency_ms,
                },
                "pool": pool_stats,
            },
        )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "database": {
                    "connected": False,
                    "latency_ms": latency_ms,
                    "error": type(exc).__name__,
                },
                "pool": pool_stats,
            },
        )


for r in (
    identity_router, tenancy_router, providers_router, agents_router, calls_router, knowledge_router,
    contacts_router, campaigns_router, tools_router, operations_router, analytics_router, experiments_router,
    compliance_router, billing_router, integrations_router, live_call_router, twilio_media_stream_router,
    coins_router, admin_coins_router, internal_tools_router, widget_router,
):
    app.include_router(r, prefix="/api/v1")

# Mount identity router at root prefix as well so both /auth/... and /api/v1/auth/... resolve seamlessly
app.include_router(identity_router)

# Mount internal tools router at root prefix as well so http://api:8000/internal/tools resolves
app.include_router(internal_tools_router)


@app.api_route("/webhooks/whatsapp", methods=["GET", "POST"])
async def root_whatsapp_webhook(request: Request):
    """Mounts WhatsApp webhook at root level /webhooks/whatsapp for standard provider webhook URLs."""
    from jkr_db.session import get_session
    from app.modules.coins.router import whatsapp_webhook, whatsapp_webhook_verification

    if request.method == "GET":
        return await whatsapp_webhook_verification(
            request,
            hub_mode=request.query_params.get("hub.mode"),
            hub_verify_token=request.query_params.get("hub.verify_token"),
            hub_challenge=request.query_params.get("hub.challenge"),
        )
    async with get_session() as db:
        return await whatsapp_webhook(request, db=db)

