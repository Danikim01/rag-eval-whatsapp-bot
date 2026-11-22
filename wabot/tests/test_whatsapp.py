import asyncio
import json

import httpx

from business.respuesta import Imagen
from wabot.media_fetch import Descargada
from wabot.whatsapp import MEDIA_CACHE_SECONDS, make_graph_image_sender, make_graph_typing_sender

JPG = Descargada(b"\xff\xd8\xff\xe0" + b"0" * 50, "image/jpeg")


class Reloj:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Entorno:
    def __init__(self, upload_status: int = 200, send_status: int = 200, imagen=JPG) -> None:
        self.requests: list[httpx.Request] = []
        self.fetches: list[str] = []
        self.upload_status = upload_status
        self.send_status = send_status
        self.imagen = imagen
        self.reloj = Reloj()
        self.counter = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/media"):
            self.counter += 1
            if self.upload_status != 200:
                return httpx.Response(self.upload_status, json={"error": "x"})
            return httpx.Response(200, json={"id": f"media-{self.counter}"})
        return httpx.Response(self.send_status, json={"messages": [{"id": "wamid"}]})

    async def fetch(self, url: str):
        self.fetches.append(url)
        return self.imagen

    def sender(self):
        return make_graph_image_sender(
            "tok",
            "123",
            "v21.0",
            fetch=self.fetch,
            transport=httpx.MockTransport(self.handler),
            clock=self.reloj,
        )

    def uploads(self):
        return [r for r in self.requests if r.url.path.endswith("/media")]

    def sends(self):
        return [r for r in self.requests if r.url.path.endswith("/messages")]


def test_sube_y_envia_por_media_id_con_caption():
    env = Entorno()
    asyncio.run(env.sender()("5491122334455", Imagen("https://e.com/a.jpg", "Remera rojo - $12000")))
    assert len(env.uploads()) == 1 and len(env.sends()) == 1
    body = json.loads(env.sends()[0].content)
    assert body["type"] == "image"
    assert body["image"] == {"id": "media-1", "caption": "Remera rojo - $12000"}
    assert body["to"] == "541122334455"
    assert env.sends()[0].headers["authorization"] == "Bearer tok"
    assert env.uploads()[0].url.path == "/v21.0/123/media"


def test_cache_por_url_evita_resubir():
    env = Entorno()
    send = env.sender()
    img = Imagen("https://e.com/a.jpg", "c")
    asyncio.run(send("1", img))
    asyncio.run(send("2", img))
    assert len(env.uploads()) == 1 and len(env.sends()) == 2
    assert env.fetches == ["https://e.com/a.jpg"]


def test_cache_expira():
    env = Entorno()
    send = env.sender()
    img = Imagen("https://e.com/a.jpg", "c")
    asyncio.run(send("1", img))
    env.reloj.now = MEDIA_CACHE_SECONDS + 1
    asyncio.run(send("1", img))
    assert len(env.uploads()) == 2


def test_descarga_fallida_no_envia_nada():
    env = Entorno(imagen=None)
    result = asyncio.run(env.sender()("1", Imagen("https://e.com/a.jpg", "c")))
    assert result is False
    assert env.requests == []


def test_upload_fallido_no_envia_y_no_cachea():
    env = Entorno(upload_status=400)
    send = env.sender()
    assert asyncio.run(send("1", Imagen("https://e.com/a.jpg", "c"))) is False
    assert env.sends() == []
    env.upload_status = 200
    assert asyncio.run(send("1", Imagen("https://e.com/a.jpg", "c"))) is True
    assert len(env.uploads()) == 2


def test_envio_fallido_devuelve_false():
    env = Entorno(send_status=500)
    assert asyncio.run(env.sender()("1", Imagen("https://e.com/a.jpg", "c"))) is False


def test_typing_sender_posts_read_receipt_with_typing_indicator():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"success": True})

    typing = make_graph_typing_sender("tok", "123", "v21.0", transport=httpx.MockTransport(handler))
    asyncio.run(typing("wamid.X"))
    assert requests[0].url.path == "/v21.0/123/messages"
    assert requests[0].headers["Authorization"] == "Bearer tok"
    assert json.loads(requests[0].content) == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.X",
        "typing_indicator": {"type": "text"},
    }


def test_typing_sender_never_raises():
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    typing = make_graph_typing_sender("tok", "123", "v21.0", transport=httpx.MockTransport(boom))
    asyncio.run(typing("wamid.X"))

    typing = make_graph_typing_sender(
        "tok", "123", "v21.0", transport=httpx.MockTransport(lambda r: httpx.Response(400, json={}))
    )
    asyncio.run(typing("wamid.X"))


def _audio_payload(message_id="wamid.A", sender="5491100000000", media_id="MEDIA9", mime="audio/ogg; codecs=opus", kind="audio"):
    return {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {"from": sender, "id": message_id, "type": kind, kind: {"id": media_id, "mime_type": mime}}
                            ]
                        }
                    }
                ]
            }
        ]
    }


def test_extract_audio_messages_parsea_audio():
    from wabot.whatsapp import InboundAudio, extract_audio_messages

    out = extract_audio_messages(_audio_payload())
    assert out == [InboundAudio("wamid.A", "5491100000000", "MEDIA9", "audio/ogg; codecs=opus", None)]


def test_extract_audio_messages_ignora_otros_tipos():
    from wabot.whatsapp import extract_audio_messages

    assert extract_audio_messages(_audio_payload(kind="image")) == []


def test_audio_ya_no_es_unsupported():
    from wabot.whatsapp import extract_unsupported_messages

    assert extract_unsupported_messages(_audio_payload()) == []
