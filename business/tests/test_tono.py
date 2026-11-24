import pytest

from business.bot import reply as reply_completo
from business.tono import EMOJI_PATTERN, MAX_EMOJIS, con_emoji, es_saludo
from business.tests.test_bot import OWNER, FakeRetriever, make_generate


def cantidad(texto):
    return len(EMOJI_PATTERN.findall(texto))


@pytest.mark.parametrize("texto", ["hola", "Hola!", "buenas", "Buen día", "buenas tardes", "hola buenas", "Holaaa", "hey"])
def test_es_saludo_detecta_saludos_puros(texto):
    assert es_saludo(texto)


@pytest.mark.parametrize("texto", ["hola, precio del buzo?", "cuanto sale el buzo", "hola quiero 3 remeras", ""])
def test_es_saludo_ignora_consultas(texto):
    assert not es_saludo(texto)


def test_con_emoji_agrega_uno_si_no_hay():
    assert cantidad(con_emoji("Tenemos stock.")) == 1


def test_con_emoji_respeta_el_que_ya_tiene():
    assert con_emoji("Listo 😊") == "Listo 😊"


def test_con_emoji_limita_el_spam():
    assert cantidad(con_emoji("Hola 😊😊😊 qué tal 🎉🎉 todo bien 👍")) == MAX_EMOJIS


def test_con_emoji_no_toca_urls():
    url = "https://wa.me/5491112345678?text=Hola%20vengo"
    out = con_emoji(f"Escribile directo acá: {url}")
    assert url in out
    assert cantidad(out) == 1


def test_con_emoji_vacio_queda_vacio():
    assert con_emoji("") == ""


def test_saludo_responde_intro_completo_con_emojis_de_bienvenida():
    out = reply_completo("hola", [], OWNER, FakeRetriever(), make_generate("answer")).texto
    assert cantidad(out) >= 2
    assert "precios" in out and "stock" in out and "envíos" in out and "pedidos" in out
    assert "¿" in out


def test_saludo_con_conversacion_previa_es_corto_y_con_emoji():
    history = [("user", "hola"), ("assistant", "intro"), ("user", "gracias"), ("assistant", "de nada")]
    out = reply_completo("buenas", history, OWNER, FakeRetriever(), make_generate("answer")).texto
    assert 1 <= cantidad(out) <= MAX_EMOJIS
    assert len(out) < 120


@pytest.mark.parametrize("label", ["answer", "clarify", "handoff"])
def test_toda_ruta_responde_con_al_menos_un_emoji(label):
    out = reply_completo("hacen bordado?", [], OWNER, FakeRetriever(), make_generate(label)).texto
    assert 1 <= cantidad(out) <= MAX_EMOJIS
