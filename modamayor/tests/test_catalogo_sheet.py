from pathlib import Path

import pytest

from modamayor.catalogo.fuente import FuenteNoDisponible, Variante
from modamayor.catalogo.sheet import SheetCatalogo

DEMO = Path(__file__).resolve().parents[1] / "catalogo" / "demo_catalogo.csv"
HEADER = "modelo,color,talle,unidades,precio,categoria,descripcion,foto_url\n"


class Reloj:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Fetcher:
    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.calls = 0
        self.fail = False

    def __call__(self, url: str) -> str:
        self.calls += 1
        if self.fail:
            raise OSError("caido")
        return self.texto


def build(texto: str | None = None) -> tuple[SheetCatalogo, Fetcher, Reloj]:
    fetcher = Fetcher(texto if texto is not None else DEMO.read_text(encoding="utf-8"))
    reloj = Reloj()
    return SheetCatalogo("https://example.com/s.csv", fetch=fetcher, clock=reloj), fetcher, reloj


def test_ac1_lee_modelo_sin_mayusculas_ni_tildes():
    cat, _, _ = build()
    variantes = cat.buscar_variantes("REMERA BASICA")
    assert variantes and all(isinstance(v, Variante) for v in variantes)
    assert {v.modelo for v in variantes} == {"Remera básica"}
    assert len(variantes) == 6


def test_ac2_filtros_color_y_talle():
    cat, _, _ = build()
    assert {v.color for v in cat.buscar_variantes("remera básica", color="Rojo")} == {"rojo"}
    unico = cat.buscar_variantes("remera básica", color="rojo", talle="m")
    assert len(unico) == 1 and unico[0].unidades == 0


def test_ac3_ambiguo_e_inexistente():
    cat, _, _ = build()
    assert {v.modelo for v in cat.buscar_variantes("remera")} == {"Remera básica", "Remera oversize"}
    assert cat.buscar_variantes("zapatillas") == []


def test_ac4_cache_60s():
    cat, fetcher, reloj = build()
    cat.buscar_variantes("jean recto")
    reloj.now = 59.0
    cat.buscar_variantes("jean recto")
    assert fetcher.calls == 1
    reloj.now = 61.0
    cat.buscar_variantes("jean recto")
    assert fetcher.calls == 2


def test_ac5_sheet_caido_usa_cache():
    cat, fetcher, reloj = build()
    cat.buscar_variantes("jean recto")
    fetcher.fail = True
    reloj.now = 120.0
    assert cat.buscar_variantes("jean recto")


def test_ac5_sheet_caido_sin_cache():
    cat, fetcher, _ = build()
    fetcher.fail = True
    with pytest.raises(FuenteNoDisponible):
        cat.buscar_variantes("jean recto")


def test_ac6_descarta_filas_invalidas():
    texto = HEADER + (
        "Gorra,rojo,U,abc,1000,accesorios,x,\n"
        "Gorra,azul,U,5,mil,accesorios,x,\n"
        "Gorra,negro,U,5,1000,accesorios,x,\n"
    )
    cat, _, _ = build(texto)
    assert [v.color for v in cat.buscar_variantes("gorra")] == ["negro"]


def test_ac6_from_env_sin_variable(monkeypatch):
    monkeypatch.delenv("CATALOGO_CSV_URL", raising=False)
    with pytest.raises(RuntimeError, match="CATALOGO_CSV_URL"):
        SheetCatalogo.from_env()


def test_ac6_from_env_con_variable(monkeypatch):
    monkeypatch.setenv("CATALOGO_CSV_URL", "https://example.com/s.csv")
    assert isinstance(SheetCatalogo.from_env(), SheetCatalogo)


def test_ac7_foto_url():
    texto = HEADER + (
        "Gorra,rojo,U,5,1000,a,x,https://example.com/g.jpg\n"
        "Gorra,azul,U,5,1000,a,x,\n"
        "Gorra,negro,U,5,1000,a,x,http://example.com/g.jpg\n"
    )
    cat, _, _ = build(texto)
    fotos = {v.color: v.foto_url for v in cat.buscar_variantes("gorra")}
    assert fotos == {"rojo": "https://example.com/g.jpg", "azul": None, "negro": None}


def test_ac7_talles_del_mismo_color_comparten_foto():
    cat, _, _ = build()
    fotos = {v.foto_url for v in cat.buscar_variantes("remera básica", color="rojo")}
    assert fotos == {"https://example.com/fotos/remera-basica-rojo.jpg"}
