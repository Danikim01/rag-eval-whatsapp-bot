import asyncio

import httpx

from wabot.media_fetch import MAX_BYTES, fetch_image, resolver_default, resolver_drive_url

JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


async def publico(host: str) -> list[str]:
    return ["8.8.8.8"]


def run(url, handler, resolver=publico):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_image(url, client=client, resolver=resolver)

    return asyncio.run(go())


def ok(data=JPG, ctype="image/jpeg"):
    return lambda request: httpx.Response(200, content=data, headers={"content-type": ctype})


def test_descarga_jpeg():
    r = run("https://example.com/a.jpg", ok())
    assert r is not None and r.data == JPG and r.mime == "image/jpeg"


def test_descarga_png():
    r = run("https://example.com/a.png", ok(PNG, "image/png"))
    assert r is not None and r.mime == "image/png"


def test_http_plano_rechazado():
    assert run("http://example.com/a.jpg", ok()) is None


def test_ip_privada_rechazada():
    async def privada(host):
        return ["10.0.0.5"]

    assert run("https://example.com/a.jpg", ok(), privada) is None


def test_loopback_y_link_local_rechazados():
    for ip in ("127.0.0.1", "169.254.169.254", "::1", "192.168.1.1"):
        async def r(host, ip=ip):
            return [ip]

        assert run("https://example.com/a.jpg", ok(), r) is None


def test_una_ip_privada_entre_varias_rechaza():
    async def mixto(host):
        return ["8.8.8.8", "10.0.0.1"]

    assert run("https://example.com/a.jpg", ok(), mixto) is None


def test_literal_ip_privada_en_url():
    assert run("https://127.0.0.1/a.jpg", ok(), resolver_default) is None


def test_content_type_no_imagen():
    assert run("https://example.com/a.jpg", ok(b"<html>", "text/html")) is None


def test_magic_bytes_no_coinciden():
    assert run("https://example.com/a.jpg", ok(b"GIF89a" + b"0" * 50, "image/jpeg")) is None


def test_gif_rechazado_aunque_declare_imagen():
    assert run("https://example.com/a.gif", ok(b"GIF89a" + b"0" * 50, "image/gif")) is None


def test_tope_de_tamano():
    grande = JPG + b"0" * MAX_BYTES
    assert run("https://example.com/a.jpg", ok(grande)) is None


def test_status_de_error():
    assert run("https://example.com/a.jpg", lambda r: httpx.Response(404)) is None


def test_excepcion_de_red_da_none():
    def boom(request):
        raise httpx.ConnectError("x")

    assert run("https://example.com/a.jpg", boom) is None


def test_redireccion_a_host_privado_rechazada():
    async def r(host):
        return ["10.0.0.1"] if host == "interno.local" else ["8.8.8.8"]

    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "https://interno.local/x.jpg"})
        return httpx.Response(200, content=JPG, headers={"content-type": "image/jpeg"})

    assert run("https://example.com/a.jpg", handler, r) is None


def test_redireccion_publica_se_sigue():
    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "https://cdn.example.org/x.jpg"})
        return httpx.Response(200, content=JPG, headers={"content-type": "image/jpeg"})

    r = run("https://example.com/a.jpg", handler)
    assert r is not None and r.data == JPG


def test_demasiadas_redirecciones():
    assert run("https://example.com/a.jpg", lambda r: httpx.Response(302, headers={"location": "https://example.com/b.jpg"})) is None


def test_link_de_drive_se_resuelve_por_id():
    assert resolver_drive_url("https://drive.google.com/file/d/ABC_123-x/view?usp=sharing") == "https://lh3.googleusercontent.com/d/ABC_123-x"
    assert resolver_drive_url("https://drive.google.com/open?id=ABC123") == "https://lh3.googleusercontent.com/d/ABC123"
    assert resolver_drive_url("https://lh3.googleusercontent.com/d/ABC123") == "https://lh3.googleusercontent.com/d/ABC123"
    assert resolver_drive_url("https://example.com/a.jpg") == "https://example.com/a.jpg"


def test_drive_link_pide_la_url_lh3():
    vistas = []

    def handler(request):
        vistas.append(str(request.url))
        return httpx.Response(200, content=JPG, headers={"content-type": "image/jpeg"})

    r = run("https://drive.google.com/file/d/ABC123/view", handler)
    assert r is not None and vistas == ["https://lh3.googleusercontent.com/d/ABC123"]
