import dataclasses

import pytest

from modamayor.respuesta import Imagen, Respuesta


def test_respuesta_sin_medios_por_defecto():
    r = Respuesta("hola")
    assert r.texto == "hola" and r.medios == ()


def test_respuesta_es_inmutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Respuesta("hola").texto = "x"


def test_imagen_con_caption():
    r = Respuesta("t", (Imagen("https://example.com/a.jpg", "Remera roja"),))
    assert r.medios[0].url.startswith("https://") and r.medios[0].caption == "Remera roja"
