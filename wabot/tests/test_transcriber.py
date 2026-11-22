import asyncio

import pytest

from wabot.transcriber import FasterWhisperTranscriber, build_transcriber


def test_sin_variable_no_hay_transcriber():
    assert build_transcriber({}) is None
    assert build_transcriber({"TRANSCRIBER": "none"}) is None
    assert build_transcriber({"TRANSCRIBER": ""}) is None


def test_backend_desconocido_falla():
    with pytest.raises(ValueError):
        build_transcriber({"TRANSCRIBER": "magia"})


def test_faster_whisper_se_construye_sin_cargar_el_modelo():
    t = build_transcriber({"TRANSCRIBER": "faster-whisper", "WHISPER_MODEL": "tiny"})
    assert isinstance(t, FasterWhisperTranscriber)
    assert t._model is None


class Segmento:
    def __init__(self, text):
        self.text = text


class ModeloFalso:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return iter([Segmento(" hola "), Segmento("quiero dos remeras")]), object()


def test_transcribe_une_segmentos_y_fuerza_espanol():
    modelo = ModeloFalso()
    t = FasterWhisperTranscriber("tiny", "cpu", "int8", model_factory=lambda: modelo)
    out = asyncio.run(t.transcribir(b"abc", "audio/ogg"))
    assert out == "hola quiero dos remeras"
    assert modelo.calls[0]["language"] == "es"
    assert modelo.calls[0]["vad_filter"] is True
