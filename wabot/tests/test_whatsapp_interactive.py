import asyncio
import json

import httpx
import pytest

from wabot.whatsapp import (
    InboundButtonReply,
    extract_button_replies,
    make_graph_interactive_sender,
    make_graph_template_sender,
)


def capture(status: int = 200):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"messages": [{"id": "w"}]})

    return seen, httpx.MockTransport(handler)


def payload(message: dict) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [message]}}]}]}


def test_interactive_body_and_buttons():
    seen, transport = capture()
    send = make_graph_interactive_sender("tok", "123", "v21.0", transport=transport)
    asyncio.run(send("5491125255035", "Pedido 12", [("aprobar:12", "Aprobar"), ("rechazar:12", "Rechazar")]))
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v21.0/123/messages"
    assert seen[0].headers["Authorization"] == "Bearer tok"
    assert body["to"] == "541125255035"
    assert body["type"] == "interactive"
    assert body["interactive"]["type"] == "button"
    assert body["interactive"]["body"] == {"text": "Pedido 12"}
    assert body["interactive"]["action"]["buttons"] == [
        {"type": "reply", "reply": {"id": "aprobar:12", "title": "Aprobar"}},
        {"type": "reply", "reply": {"id": "rechazar:12", "title": "Rechazar"}},
    ]


@pytest.mark.parametrize("buttons", [[], [("a", "x")] * 4, [("a", "x" * 21)]])
def test_interactive_rejects_invalid_buttons(buttons):
    seen, transport = capture()
    send = make_graph_interactive_sender("tok", "123", "v21.0", transport=transport)
    with pytest.raises(ValueError):
        asyncio.run(send("1", "b", buttons))
    assert seen == []


def test_interactive_raises_on_http_error():
    _, transport = capture(400)
    send = make_graph_interactive_sender("tok", "123", "v21.0", transport=transport)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(send("1", "b", [("a", "A")]))


def test_template_params_in_order_and_payloads():
    seen, transport = capture()
    send = make_graph_template_sender("tok", "123", "v21.0", transport=transport)
    asyncio.run(send("5491125255035", "borrador_pendiente", ["12", "cli", "Remera x6", "6.000"], ["aprobar:12", "rechazar:12"]))
    template = json.loads(seen[0].content)["template"]
    assert template["name"] == "borrador_pendiente"
    assert template["language"] == {"code": "es_AR"}
    body, b0, b1 = template["components"]
    assert [p["text"] for p in body["parameters"]] == ["12", "cli", "Remera x6", "6.000"]
    assert b0 == {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [{"type": "payload", "payload": "aprobar:12"}]}
    assert b1["index"] == "1" and b1["parameters"][0]["payload"] == "rechazar:12"


def test_template_without_buttons_has_only_body():
    seen, transport = capture()
    send = make_graph_template_sender("tok", "123", "v21.0", transport=transport)
    asyncio.run(send("1", "pedido_aprobado", ["a", "b", "c", "d"], []))
    components = json.loads(seen[0].content)["template"]["components"]
    assert [c["type"] for c in components] == ["body"]


def test_extract_button_reply_from_interactive():
    message = {
        "id": "wamid.1",
        "from": "5491125255035",
        "timestamp": "100",
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": {"id": "aprobar:12", "title": "Aprobar"}},
    }
    assert extract_button_replies(payload(message)) == [InboundButtonReply("wamid.1", "5491125255035", "aprobar:12", 100.0)]


def test_extract_button_reply_from_template_payload():
    message = {"id": "wamid.2", "from": "549", "type": "button", "button": {"payload": "rechazar:7", "text": "Rechazar"}}
    assert extract_button_replies(payload(message))[0].button_id == "rechazar:7"


@pytest.mark.parametrize(
    "message",
    [
        {"id": "1", "from": "5", "type": "text", "text": {"body": "hola"}},
        {"id": "1", "from": "5", "type": "interactive", "interactive": {"type": "list_reply", "list_reply": {"id": "x"}}},
        {"id": "1", "from": "5", "type": "interactive", "interactive": {"type": "button_reply", "button_reply": {}}},
    ],
)
def test_extract_button_reply_ignores_others(message):
    assert extract_button_replies(payload(message)) == []
