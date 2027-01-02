"""One confirmation payload per persisted appointment, shared by booking paths."""
from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_db.business_evidence import contains_example, public_profile
from jkr_db.models.tenancy import Workspace
from jkr_db.models.tools import Appointment, FollowUpTask


def utc_slot(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _single_line(value: str) -> str:
    # WhatsApp template variables must not contain newlines.
    return " ".join(value.split())


APPOINTMENT_PURPOSES = ("appointment_reminder", "transactional", "service")
SANDBOX = "+14155238886"


def sandbox_age(recipient: str, now: datetime) -> timedelta | None:
    """Operator attests a single successful Sandbox join. Never infer it from a call."""
    if not recipient or recipient != os.getenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "").strip():
        return None
    try:
        joined = datetime.fromisoformat(os.getenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", "").strip())
    except ValueError:
        return None
    if joined.tzinfo is None:
        return None
    age = now - joined
    return age if timedelta(0) <= age < timedelta(days=3) else None


def appointment_site(state: dict, location: str | None) -> dict:
    """Only the call's published branch directory may supply an address or pin."""
    profile = state.get("business_profile") or {}
    branches = public_profile(profile).get("branches") if isinstance(profile, dict) else None
    if not isinstance(branches, list) or not branches:
        return {}
    selected = state.get("selected_branch")
    if not selected and not location and len(branches) != 1:
        return {}
    matches = [b for b in branches if isinstance(b, dict)
               and (not selected or b.get("name") == selected)
               and (not location or location in (b.get("name"), b.get("address")))]
    if len(matches) != 1:
        return {}
    branch = matches[0]
    name, address, link = (branch.get(k, "") for k in ("name", "address", "maps_url"))
    if not all(isinstance(t, str) and t.strip() and not re.search(r"https?://|www\.", t, re.I)
               for t in (name, address)):
        return {}
    site = {"name": _single_line(name), "address": _single_line(address)}
    phone = branch.get("phone") or profile.get("phone")
    if isinstance(phone, str) and re.fullmatch(r"\+?[0-9][0-9 ()-]{5,21}[0-9]", phone):
        site["phone"] = phone
    if not isinstance(link, str) or not link or len(link) > 500 or re.search(r"[\s\\\x00-\x1f]", link):
        return site
    try:
        url = urlsplit(link)
    except ValueError:
        return site
    if url.scheme == "https" and (
        (url.netloc == "maps.app.goo.gl" and re.fullmatch(r"/[A-Za-z0-9_-]+/?", url.path))
        or (url.netloc in {"www.google.com", "google.com"} and url.path.startswith("/maps/") and len(url.path) > 6)
        or (url.netloc == "maps.google.com" and url.path in ("", "/", "/maps") and url.query)
    ):
        site["maps_url"] = link
    return site


def build_appointment_confirmation(
    appointment: Appointment, workspace: Workspace, *, action: str = "booked", language: str | None = None, customer_name: str | None = None,
    site: dict | None = None, business_name: str | None = None,
) -> dict:
    allowed = {"booked": {"scheduled", "confirmed"}, "rescheduled": {"rescheduled"},
               "cancelled": {"cancelled"}, "reminder": {"scheduled", "confirmed", "rescheduled"}}
    if appointment.status not in allowed.get(action, set()) or not appointment.scheduled_for:
        raise ValueError("Appointment is not confirmed")
    scheduled = appointment.scheduled_for
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=UTC)
    local_time = scheduled.astimezone(ZoneInfo(workspace.timezone))
    language = (language or workspace.default_language or "en").lower().split("-")[0]
    # Local-language templates are optional. Explicit English fallback is allowed
    # only when an approved English template has actually been configured.
    template_language = language if language in {"te", "hi"} else "en"
    prefix = "TWILIO_WHATSAPP_APPOINTMENT"
    if action != "booked":
        prefix += "_" + action.upper()
    sid = os.getenv(f"{prefix}_CONTENT_SID_{template_language.upper()}", "").strip()
    sandbox = os.getenv("TWILIO_WHATSAPP_FROM", "").strip().removeprefix("whatsapp:") == SANDBOX
    if sandbox:
        sid = ""
    elif not sid:
        template_language = "en"
        sid = (os.getenv(f"{prefix}_CONTENT_SID_EN") or
               os.getenv(f"{prefix}_CONTENT_SID") or "").strip()
    if contains_example([business_name or workspace.name, customer_name, site]):
        raise ValueError("Unverified example in notification")
    name = _single_line(business_name or workspace.name)
    date = local_time.strftime("%d-%m-%Y")
    time = local_time.strftime("%I:%M %p %Z")
    site = site or {}
    address = " · ".join(filter(None, (site.get("name"), site.get("address"))))
    link = site.get("maps_url", "")
    location = " · ".join(filter(None, (address, link))) or "—"
    customer = _single_line(customer_name or {"en": "Customer", "te": "కస్టమర్", "hi": "ग्राहक"}[template_language])
    title, hello, confirmed, day, hour, place, thanks = {
        "en": ("Appointment Confirmed", "Hello", f"Your appointment at {name} is confirmed.", "Date", "Time", "Address", "Thank you for choosing us!"),
        "te": ("అపాయింట్‌మెంట్ ఖరారైంది", "నమస్కారం", f"{name}లో మీ అపాయింట్‌మెంట్ ఖరారైంది.", "తేదీ", "సమయం", "చిరునామా", "ధన్యవాదాలు!"),
        "hi": ("अपॉइंटमेंट की पुष्टि", "नमस्ते", f"{name} में आपकी अपॉइंटमेंट पक्की हो गई है।", "तारीख", "समय", "पता", "धन्यवाद!"),
    }[template_language]
    lines = [title, "", f"{hello} {customer}!", confirmed, f"{day}: {date}", f"{hour}: {time}"]
    if address:
        lines.append(f"{place}: {address}")
    if link:
        lines.append(f"Google Maps: {link}")
    if site.get("phone"):
        lines.append(f"☎ {site['phone']}")
        location = " · ".join((location, site["phone"]))
    reference = str(appointment.id)
    if action == "booked":
        reference_label = {"en": "Booking reference", "te": "బుకింగ్ రిఫరెన్స్", "hi": "बुकिंग संदर्भ"}[template_language]
        lines.append(f"{reference_label}: {reference}")
    body = "\n".join([*lines, "", thanks])
    instructions = {
        "en": "Reply to this message to reschedule.",
        "te": "సమయం మార్చాలంటే ఈ సందేశానికి ప్రత్యుత్తరం ఇవ్వండి.",
        "hi": "समय बदलने के लिए इस संदेश का जवाब दें।",
    }[template_language]
    if action != "booked":
        label = {
            "cancelled": {"en": "Appointment cancelled", "te": "అపాయింట్‌మెంట్ రద్దయింది", "hi": "अपॉइंटमेंट रद्द हो गई है"},
            "rescheduled": {"en": "Appointment rescheduled", "te": "అపాయింట్‌మెంట్ సమయం మారింది", "hi": "अपॉइंटमेंट का समय बदल गया है"},
            "reminder": {"en": "Appointment reminder", "te": "అపాయింట్‌మెంట్ గుర్తు", "hi": "अपॉइंटमेंट का रिमाइंडर"},
        }[action][template_language]
        body = f"{name} — {label}. {date}, {time}. {location}."
        instructions = label
    return {
        "body": body,
        "content_sid": sid,
        "content_variables": {"1": name, "2": date, "3": time, "4": location, "5": reference, "6": customer, "7": instructions},
        "template_language": template_language,
    }


def appointment_calendar_links(appointment: Appointment, workspace: Workspace) -> dict:
    """Calendar links for the operator's follow-up task, not extra messages."""
    from jkr_db.calendar_invite import generate_google_calendar_url, signed_calendar_download_url

    base = (os.getenv("API_BASE_URL") or os.getenv("NEXT_PUBLIC_API_URL") or "").rstrip("/")
    secret = os.getenv("SESSION_SECRET")
    links = {"google_calendar_url": generate_google_calendar_url(
        summary=f"Appointment with {workspace.name}",
        description="Confirmed appointment",
        start_time=appointment.scheduled_for,
        duration_minutes=appointment.duration_minutes or 30,
        location=appointment.location or "",
    )}
    if base and secret:
        links["ics_download_url"] = signed_calendar_download_url(
            appointment_id=appointment.id, workspace_id=workspace.id,
            api_base_url=base, secret=secret,
        )
    return links


async def get_appointment_workspace(db: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    workspace = (await db.execute(select(Workspace).where(Workspace.id == workspace_id))).scalar_one_or_none()
    if workspace is None:
        raise ValueError("Appointment workspace not found")
    return workspace


async def send_appointment_confirmation(
    db: AsyncSession, *, appointment: Appointment,
    task_id: uuid.UUID | None = None, agent_version_id: uuid.UUID | None = None, simulate: bool = False, callback_url: str | None = None,
):
    """Run the normal enabled-tool/consent path. Stable ID also covers replay."""
    from jkr_db.tools_engine import execute_tool

    # No fabricated customer destination or slot supplied by an LLM.
    return await execute_tool(
        db, workspace_id=appointment.workspace_id, tool_name="send_whatsapp",
        tool_input={"appointment_id": str(appointment.id), "simulate": simulate, "callback_url": callback_url,
                    **({"notification_id": str(task_id)} if task_id else {})},
        idempotency_key=f"appointment-confirmation:{appointment.workspace_id}:{appointment.id}",
        call_session_id=appointment.call_session_id, contact_id=appointment.contact_id,
        agent_version_id=agent_version_id,
    )


async def queue_appointment_confirmation(db: AsyncSession, *, appointment: Appointment, call_state: dict | None = None) -> dict:
    """Commit the notification intent with its booking. Only the worker sends."""
    return await queue_change(db, appointment=appointment, action="booked", site=appointment_site(call_state or {}, appointment.location))


async def queue_change(db: AsyncSession, *, appointment: Appointment, action: str, site: dict | None = None) -> dict:
    workspace = await get_appointment_workspace(db, appointment.workspace_id)
    scheduled = utc_slot(appointment.scheduled_for)
    if action == "rescheduled" and appointment.call_session_id:
        original = await db.scalar(select(FollowUpTask).where(
            FollowUpTask.workspace_id == appointment.workspace_id,
            FollowUpTask.contact_id == appointment.contact_id,
            FollowUpTask.call_session_id == appointment.call_session_id,
            FollowUpTask.channel == "whatsapp",
            FollowUpTask.payload["appointment_id"].as_string() == str(appointment.id),
            FollowUpTask.payload["outcome_category"].as_string() == "appointment_booked",
        ).limit(1))
        prior = original.payload.get("site") if original else None
        if prior and (not appointment.location or appointment.location in (prior["name"], prior["address"])):
            site = prior
    if action != "booked":
        # The worker takes task locks first. Skip claims already in flight.
        pending = await db.scalars(select(FollowUpTask).where(
            FollowUpTask.workspace_id == appointment.workspace_id, FollowUpTask.channel == "whatsapp",
            FollowUpTask.payload["appointment_id"].as_string() == str(appointment.id),
            FollowUpTask.payload["delivery_status"].as_string().in_(["queued", "awaiting_consent"]),
        ).with_for_update(skip_locked=True))
        for previous in pending:
            previous.status = "completed"
            previous.payload = {**previous.payload, "delivery_status": "superseded"}
    task = FollowUpTask(
        workspace_id=appointment.workspace_id, contact_id=appointment.contact_id,
        call_session_id=appointment.call_session_id, channel="whatsapp", status="pending",
        payload={"outcome_category": "appointment_" + action, "appointment_id": str(appointment.id),
                 "slot": scheduled.isoformat(), "site": site or {},
                 "delivery_status": "queued", **({} if action == "cancelled" else appointment_calendar_links(appointment, workspace))},
    )
    db.add(task)
    await db.flush()
    if action in {"booked", "rescheduled"} and os.getenv("APPOINTMENT_REMINDERS_ENABLED", "").lower() == "true":
        due = scheduled - timedelta(hours=24)
        if due > datetime.now(UTC):
            db.add(FollowUpTask(
                workspace_id=appointment.workspace_id, contact_id=appointment.contact_id,
                call_session_id=appointment.call_session_id, channel="whatsapp", status="pending",
                scheduled_for=due, payload={**task.payload, "outcome_category": "appointment_reminder"},
            ))
    return {"status": "queued", "task_id": str(task.id)}
