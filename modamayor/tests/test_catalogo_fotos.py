import pytest
from pydantic import ValidationError

from modamayor.catalogo.fotos import DatosInvalidos, Foto, FotosSheet, parse_fotos_csv

CABECERA = "foto_id,modelo_id,color,orden,archivo,url\n"
CSV = CABECERA + (
    "blazer-beige-01,blazer,beige,1,blazer_beige_frontal.png,https://x.test/beige1.jpg\n"
    "blazer-beige-02,blazer,beige,2,blazer_beige.png,https://x.test/beige2.jpg\n"
    "blazer-marino-01,blazer,marino,1,blazer_marino.png,https://x.test/marino1.jpg\n"
    "pollera-negro-01,pollera,negro,1,pollera_negro_frontal.png,https://x.test/negro1.jpg\n"
)


class Reloj:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_foto_rechaza_url_no_https():
    with pytest.raises(ValidationError):
        Foto(
            foto_id="a", modelo_id="b", color="c", orden=1,
            archivo="a.png", url="http://x.test/a.jpg",
        )


def test_parse_devuelve_fotos_tipadas():
    fotos = parse_fotos_csv(CSV)
    assert len(fotos) == 4
    assert fotos[0].modelo_id == "blazer"
    assert fotos[1].orden == 2


@pytest.mark.parametrize(
    "fila, motivo",
    [
        ("a,blazer,beige,uno,true,a.png,https://x.test/a.jpg", "orden"),
        ("a,blazer,beige,1,a.png,http://x.test/a.jpg", "https"),
        ("a,,beige,1,a.png,https://x.test/a.jpg", "modelo_id"),
        ("a,blazer,,1,a.png,https://x.test/a.jpg", "color"),
        ("a,blazer,beige,-1,true,a.png,https://x.test/a.jpg", "orden"),
    ],
)
def test_parse_estricto_falla_con_fila_y_motivo(fila, motivo):
    with pytest.raises(DatosInvalidos) as exc:
        parse_fotos_csv(CABECERA + fila + "\n")
    assert "fila 2" in str(exc.value)
    assert motivo in str(exc.value)


def test_parse_falla_con_foto_id_duplicado():
    fila = "a,blazer,beige,1,a.png,https://x.test/a.jpg\n"
    with pytest.raises(DatosInvalidos) as exc:
        parse_fotos_csv(CABECERA + fila + fila)
    assert "fila 3" in str(exc.value)
    assert "foto_id" in str(exc.value)


def test_parse_falla_si_falta_columna():
    with pytest.raises(DatosInvalidos) as exc:
        parse_fotos_csv("modelo,foto_url\nBlazer,https://x.test/a.jpg\n")
    assert "columnas" in str(exc.value)


def test_fotos_del_color_ordenadas_por_orden():
    sheet = FotosSheet("u", fetch=lambda u: CSV)
    urls, es_ref = sheet.fotos_de("blazer", "beige")
    assert urls == ["https://x.test/beige1.jpg", "https://x.test/beige2.jpg"]
    assert es_ref is False


def test_color_se_normaliza_por_raiz():
    sheet = FotosSheet("u", fetch=lambda u: CSV)
    assert sheet.fotos_de("blazer", "Beiges")[0] == [
        "https://x.test/beige1.jpg",
        "https://x.test/beige2.jpg",
    ]


def test_color_inexistente_no_devuelve_fotos_de_otro_color():
    sheet = FotosSheet("u", fetch=lambda u: CSV)
    assert sheet.fotos_de("blazer", "negro") == ([], False)


def test_hoja_con_columna_principal_sobrante_se_tolera():
    texto = (
        "foto_id,modelo_id,color,orden,principal,archivo,url\n"
        "a,blazer,beige,1,true,a.png,https://x.test/a.jpg\n"
    )
    assert len(parse_fotos_csv(texto)) == 1


def test_modelo_sin_fotos_devuelve_vacio():
    sheet = FotosSheet("u", fetch=lambda u: CSV)
    assert sheet.fotos_de("camisa", "beige") == ([], False)


def test_cache_de_60_segundos():
    reloj = Reloj()
    llamadas = []

    def fetch(u):
        llamadas.append(u)
        return CSV

    sheet = FotosSheet("u", fetch=fetch, clock=reloj)
    sheet.fotos_de("blazer", "beige")
    reloj.now = 59
    sheet.fotos_de("blazer", "beige")
    assert len(llamadas) == 1
    reloj.now = 61
    sheet.fotos_de("blazer", "beige")
    assert len(llamadas) == 2


def test_fuente_caida_sin_cache_devuelve_vacio():
    def fetch(u):
        raise OSError("caido")

    sheet = FotosSheet("u", fetch=fetch)
    assert sheet.fotos_de("blazer", "beige") == ([], False)


def test_hoja_invalida_sin_cache_devuelve_vacio():
    sheet = FotosSheet("u", fetch=lambda u: "modelo,foto_url\nx,https://x.test/a\n")
    assert sheet.fotos_de("blazer", "beige") == ([], False)


def test_fuente_caida_con_cache_usa_ultimo_valor():
    reloj = Reloj()
    estado = {"ok": True}

    def fetch(u):
        if not estado["ok"]:
            raise OSError("caido")
        return CSV

    sheet = FotosSheet("u", fetch=fetch, clock=reloj)
    sheet.fotos_de("blazer", "beige")
    estado["ok"] = False
    reloj.now = 100
    urls, _ = sheet.fotos_de("blazer", "beige")
    assert urls[0] == "https://x.test/beige1.jpg"


def test_from_env_sin_variable_devuelve_none(monkeypatch):
    monkeypatch.delenv("FOTOS_CSV_URL", raising=False)
    assert FotosSheet.from_env() is None
    monkeypatch.setenv("FOTOS_CSV_URL", "file:///x.csv")
    assert FotosSheet.from_env() is not None
