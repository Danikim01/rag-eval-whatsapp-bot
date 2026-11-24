import pytest

from business.agent.tools_medidas import ConsultarMedidasArgs, build_consultar_medidas
from business.catalogo.fuente import Variante
from business.catalogo.medidas import DatosInvalidos, MedidasSheet, parse_detalle_csv, parse_medidas_csv

MEDIDAS = "modelo_id,talle,medida,cm\npollera-mini,T1,cintura,64\npollera-mini,T1,largo,38\npollera-mini,T2,cintura,68\npollera-mini,T2,largo,38.5\n"
DETALLE = "modelo_id,tela,detalles\npollera-mini,Bengalina elastizada,Cierre trasero\n"


def sheet(medidas=MEDIDAS, detalle=DETALLE):
    return MedidasSheet("m", "d", fetch=lambda url: medidas if url == "m" else detalle)


def variante(modelo_id="pollera-mini", modelo="Pollera mini"):
    return Variante(modelo_id=modelo_id, modelo=modelo, color="Negro", talle="T1", unidades=1, precio=1, categoria="polleras", descripcion="", foto_url=None)


class Fuente:
    def buscar_variantes(self, modelo, color=None, talle=None):
        return [variante()] if "pollera" in modelo.lower() else []


def test_parse_medidas_reads_rows():
    filas = parse_medidas_csv(MEDIDAS)
    assert len(filas) == 4 and filas[3].cm == 38.5


@pytest.mark.parametrize("texto", ["a,b\n1,2\n", "modelo_id,talle,medida,cm\nx,T1,cintura,abc\n", "modelo_id,talle,medida,cm\nx,T1,cintura,-3\n"])
def test_parse_medidas_rejects_bad_input(texto):
    with pytest.raises(DatosInvalidos):
        parse_medidas_csv(texto)


def test_parse_detalle_requires_columns():
    with pytest.raises(DatosInvalidos):
        parse_detalle_csv("modelo_id,tela\nx,y\n")


def test_ficha_returns_measures_for_size():
    ficha = sheet().ficha("pollera-mini", "T2")
    assert ficha.medidas == {"cintura": 68.0, "largo": 38.5}
    assert ficha.tela == "Bengalina elastizada" and ficha.detalles == "Cierre trasero"


def test_ficha_normalizes_talle():
    assert sheet().ficha("pollera-mini", "2").medidas["cintura"] == 68.0
    assert sheet().ficha("pollera-mini", "t2").medidas["cintura"] == 68.0


def test_ficha_unknown_size_keeps_detail_without_measures():
    ficha = sheet().ficha("pollera-mini", "T9")
    assert ficha.medidas == {} and ficha.tela == "Bengalina elastizada"


def test_ficha_unknown_model_is_none():
    assert sheet().ficha("otro", "T1") is None


def test_sheet_down_returns_none_and_recovers():
    estado = {"ok": False}

    def fetch(url):
        if not estado["ok"]:
            raise OSError("down")
        return MEDIDAS if url == "m" else DETALLE

    s = MedidasSheet("m", "d", fetch=fetch, ttl=0)
    assert s.ficha("pollera-mini", "T1") is None
    estado["ok"] = True
    assert s.ficha("pollera-mini", "T1") is not None


def test_from_env_requires_both_urls(monkeypatch):
    monkeypatch.delenv("MEDIDAS_CSV_URL", raising=False)
    monkeypatch.delenv("DETALLE_CSV_URL", raising=False)
    assert MedidasSheet.from_env() is None
    monkeypatch.setenv("MEDIDAS_CSV_URL", "https://x/m")
    assert MedidasSheet.from_env() is None
    monkeypatch.setenv("DETALLE_CSV_URL", "https://x/d")
    assert MedidasSheet.from_env() is not None


def test_tool_answers_with_measures_and_fabric():
    tool = build_consultar_medidas(Fuente(), sheet())
    out = tool.run({"modelo": "Pollera mini", "talle": "T2"})
    assert "cintura 68 cm" in out and "largo 38.5 cm" in out and "Bengalina elastizada" in out


def test_tool_without_talle_lists_all_sizes():
    out = build_consultar_medidas(Fuente(), sheet()).run({"modelo": "Pollera mini"})
    assert "T1" in out and "T2" in out


def test_tool_unknown_model_says_so():
    out = build_consultar_medidas(Fuente(), sheet()).run({"modelo": "zapatilla"})
    assert "no encontre" in out.lower()


def test_tool_model_without_data_tells_not_to_invent():
    out = build_consultar_medidas(Fuente(), sheet("modelo_id,talle,medida,cm\n", "modelo_id,tela,detalles\n")).run({"modelo": "Pollera mini"})
    assert "no inventes" in out.lower()


def test_tool_rejects_empty_model():
    out = build_consultar_medidas(Fuente(), sheet()).run({"modelo": ""})
    assert "Error en los argumentos" in out


def test_args_model_has_optional_talle():
    assert ConsultarMedidasArgs(modelo="x").talle is None
