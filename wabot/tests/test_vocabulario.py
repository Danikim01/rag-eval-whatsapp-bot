import asyncio

from wabot.transcriber import FasterWhisperTranscriber
from wabot.vocabulario import Vocabulario

TERMINOS = ["Pollera mini bengalina", "Campera cuello redondo bengalina", "Pantalón chupin pasacinto", "polleras", "camperas", "pantalones", "Negro", "Marino"]


def vocab() -> Vocabulario:
    return Vocabulario.desde_terminos(TERMINOS)


def test_corrige_palabra_cercana_al_catalogo():
    assert vocab().corregir("y dame tres pocheras negras hasta el 3") == "y dame tres polleras negras hasta el 3"


def test_no_toca_palabras_conocidas():
    assert vocab().corregir("quiero polleras negras") == "quiero polleras negras"


def test_no_toca_palabras_cortas_ni_lejanas():
    assert vocab().corregir("hola quiero ver el precio por favor") == "hola quiero ver el precio por favor"


def test_respeta_acentos_y_puntuacion():
    assert vocab().corregir("¿Qué tipo de pocheras tenés?") == "¿Qué tipo de polleras tenés?"


def test_exige_misma_inicial():
    assert vocab().corregir("las colleras") == "las colleras"


def test_prompt_lista_terminos_unicos():
    p = vocab().prompt()
    assert "polleras" in p and "bengalina" in p
    assert p.count("polleras") == 1


def test_vocabulario_vacio_no_cambia_nada():
    v = Vocabulario.desde_terminos([])
    assert v.corregir("pocheras") == "pocheras"
    assert v.prompt() == ""


class Segmento:
    def __init__(self, text):
        self.text = text


class ModeloFalso:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return iter([Segmento("dame tres pocheras")]), object()


def test_transcriber_usa_prompt_y_corrige():
    modelo = ModeloFalso()
    t = FasterWhisperTranscriber("tiny", "cpu", "int8", model_factory=lambda: modelo, vocabulario=vocab())
    out = asyncio.run(t.transcribir(b"abc", "audio/ogg"))
    assert out == "dame tres polleras"
    assert "polleras" in modelo.calls[0]["initial_prompt"]
