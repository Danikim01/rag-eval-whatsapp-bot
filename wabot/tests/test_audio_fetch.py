import asyncio

import httpx

from wabot.audio_fetch import MAX_AUDIO_BYTES, make_graph_audio_fetcher

OGG = b"OggS" + b"0" * 100


def run(handler, media_id="MEDIA1"):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            fetch = make_graph_audio_fetcher("tok", "v9.0", client=client)
            return await fetch(media_id)

    return asyncio.run(go())


def meta_handler(meta_json=None, binary=OGG, ctype="audio/ogg", seen=None):
    meta_json = meta_json or {"url": "https://lookaside.example.com/a", "mime_type": "audio/ogg; codecs=opus"}

    def handler(request):
        if seen is not None:
            seen.append(request)
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json=meta_json)
        return httpx.Response(200, content=binary, headers={"content-type": ctype})

    return handler


def test_descarga_en_dos_pasos_con_bearer():
    seen = []
    r = run(meta_handler(seen=seen))
    assert r is not None and r.data == OGG and r.mime == "audio/ogg"
    assert str(seen[0].url) == "https://graph.facebook.com/v9.0/MEDIA1"
    assert all(req.headers["authorization"] == "Bearer tok" for req in seen)
    assert len(seen) == 2


def test_rechaza_mime_no_audio():
    assert run(meta_handler({"url": "https://x.example.com/a", "mime_type": "image/png"}, ctype="image/png")) is None


def test_rechaza_url_no_https():
    assert run(meta_handler({"url": "http://x.example.com/a", "mime_type": "audio/ogg"})) is None


def test_rechaza_si_excede_el_limite():
    assert run(meta_handler(binary=b"0" * (MAX_AUDIO_BYTES + 1))) is None


def test_error_http_devuelve_none():
    assert run(lambda request: httpx.Response(404)) is None


def test_excepcion_devuelve_none():
    def boom(request):
        raise httpx.ConnectError("x")

    assert run(boom) is None
