"""Pytest suite verifying Dograh workflow engine migration."""

import uuid
import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from app.providers.dograh import dograh_engine, load_kelly_workflow_definition


def test_dograh_workflow_schema():
    wf = load_kelly_workflow_definition()
    assert wf["name"] == "Kelly Assistant (Multilingual te-IN/hi-IN/en-IN)"
    assert wf["stt"]["provider"] == "sarvam"
    assert wf["stt"]["model"] == "saarika:v2.5"
    assert wf["tts"]["provider"] == "sarvam"
    assert wf["tts"]["model"] == "bulbul:v3-beta"
    assert "te-IN" in wf["tts"]["language_speakers"]
    
    nodes = {n["id"]: n for n in wf["workflow_definition"]["nodes"]}
    assert "start-call" in nodes
    assert "agent-conversation" in nodes
    assert "end-call" in nodes
    assert nodes["start-call"]["data"]["allow_interrupt"] is True
    assert nodes["agent-conversation"]["data"]["allow_interrupt"] is True

    tools = {t["id"]: t for t in wf["workflow_definition"]["tools"]}
    assert "book_appointment" in tools
    assert "send_whatsapp" in tools


@pytest.mark.asyncio
async def test_dograh_session_turn_and_tool_execution():
    call_id = uuid.uuid4()
    context = {
        "contact_name": "Suresh Babu",
        "is_mock": True,
        "language": "te-IN",
        "business_identity": "Aaha Dental Care",
    }
    session = dograh_engine.create_session(call_id, initial_context=context)
    
    # 1. StartCall greeting
    greeting = session.get_greeting()
    assert "ఆహా డెంటల్ కేర్" in greeting
    
    # 2. Interruption / Barge-in check
    interruption = session.handle_user_utterance("ఆగండి, నాకు ఒక డౌట్ ఉంది")
    assert interruption.classification.value == "meaningful"
    assert interruption.stop_latency_ms == 120

    # 3. User turn triggering booking
    state = {"recent_turns": [{"speaker": "agent", "text": greeting}]}
    reply, tools_run, trace = await session.execute_turn(
        customer_text="రేపు ఉదయం 11 గంటలకు అపాయింట్‌మెంట్ బుక్ చేయండి",
        state=state,
    )
    
    assert trace.engine == "dograh"
    assert trace.workflow_id == "kelly_assistant"
    assert trace.current_node_id == "end-call"
    assert len(tools_run) == 1
    assert tools_run[0]["tool"] == "book_appointment"
    assert tools_run[0]["result"]["success"] is True
    assert tools_run[0]["result"]["status"] == "simulated"
    assert "సిమ్యులేషన్" in reply
    assert state["tool_results"]["book_appointment"]["mock"] is True


@pytest.mark.asyncio
async def test_dograh_session_decline_graceful_close():
    call_id = uuid.uuid4()
    context = {
        "contact_name": "Sunil",
        "is_mock": True,
        "language": "te-IN",
        "business_identity": "Aaha Dental Care",
    }
    session = dograh_engine.create_session(call_id, initial_context=context)
    
    state = {"recent_turns": []}
    reply, tools_run, trace = await session.execute_turn(
        customer_text="నాకు వద్దు అండి, ఇంట్రెస్ట్ లేదు",
        state=state,
    )
    
    assert trace.engine == "dograh"
    assert trace.current_node_id == "end-call"
    assert len(tools_run) == 0  # No tools triggered on decline
    assert "ధన్యవాదాలు" in reply


@pytest.mark.asyncio
async def test_mock_tools_do_not_open_network_client(monkeypatch):
    from app.providers import dograh
    client = Mock(side_effect=AssertionError("Simulation must not touch network"))
    monkeypatch.setattr(dograh.httpx, "AsyncClient", client)
    session = dograh_engine.create_session(uuid.uuid4(), initial_context={"is_mock": True})
    for tool in ("book_appointment", "send_whatsapp", "call_transfer"):
        result = await session._invoke_http_tool(tool_name=tool, payload={})
        assert result["status"] == "simulated"
    client.assert_not_called()


@pytest.mark.asyncio
async def test_real_callback_requires_context_and_forwards_service_auth(monkeypatch):
    from app import config
    from app.providers import dograh
    token = "secure-test-token-with-at-least-32-chars"
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(
        app_env="production", internal_service_token=token,
    ))
    response = SimpleNamespace(status_code=200, json=lambda: {"status": "succeeded", "success": True})
    client = AsyncMock()
    client.post.return_value = response
    contextmanager = AsyncMock()
    contextmanager.__aenter__.return_value = client
    constructor = Mock(return_value=contextmanager)
    monkeypatch.setattr(dograh.httpx, "AsyncClient", constructor)
    workspace, call = uuid.uuid4(), uuid.uuid4()
    session = dograh_engine.create_session(call, initial_context={
        "workspace_id": str(workspace), "customer_phone": "+12025550101",
    }, api_base_url="https://api.example.test")
    result = await session._invoke_http_tool(tool_name="book_appointment", payload={"preferred_date": "tomorrow"})
    assert result["success"] is True
    client.post.assert_awaited_once_with(
        "https://api.example.test/api/v1/internal/tools/book_appointment",
        json={"workspace_id": str(workspace), "call_session_id": str(call),
              "preferred_date": "tomorrow", "phone_number": "+12025550101"},
        headers={"X-Internal-Token": token},
    )
    response.status_code = 401
    result = await session._invoke_http_tool(tool_name="book_appointment", payload={})
    assert result == {"success": False, "status": "failed", "status_code": 401}

    constructor.reset_mock()
    missing = dograh_engine.create_session(uuid.uuid4(), initial_context={})
    assert (await missing._invoke_http_tool(tool_name="book_appointment", payload={}))["success"] is False
    constructor.assert_not_called()


@pytest.mark.asyncio
async def test_missing_slot_requests_more_detail_without_booking(monkeypatch):
    session = dograh_engine.create_session(uuid.uuid4(), initial_context={
        "language": "en-IN", "is_mock": True,
    })
    invoke = AsyncMock()
    monkeypatch.setattr(session, "_invoke_http_tool", invoke)
    state = {}
    reply, tools, _ = await session.execute_turn(customer_text="book an appointment", state=state)
    assert "date and exact time" in reply
    assert state["objective_status"] == "in_progress"
    assert tools == []
    invoke.assert_not_awaited()
