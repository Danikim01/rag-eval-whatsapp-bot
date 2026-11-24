from pathlib import Path

import pytest

from business.catalogo.fuente import FuenteNoDisponible, Variante
from business.catalogo.sheet import SheetCatalogo

DEMO = Path(__file__).resolve().parent / "fixtures" / "catalogo_fixture.csv"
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


def test_respuesta_basura_no_pisa_la_cache():
    cat, fetcher, reloj = build()
    assert cat.buscar_variantes("jean recto")
    fetcher.texto = "<html>Inicia sesion</html>"
    reloj.now = 120.0
    assert cat.buscar_variantes("jean recto")


def test_respuesta_basura_sin_cache_es_fuente_caida():
    cat, _, _ = build("<html>Inicia sesion</html>")
    with pytest.raises(FuenteNoDisponible):
        cat.buscar_variantes("jean recto")


def test_csv_vacio_sin_cache_es_fuente_caida():
    cat, _, _ = build(HEADER)
    with pytest.raises(FuenteNoDisponible):
        cat.buscar_variantes("jean recto")


def test_fuente_caida_con_cache_no_reintenta_en_cada_consulta():
    cat, fetcher, reloj = build()
    cat.buscar_variantes("jean recto")
    fetcher.fail = True
    reloj.now = 120.0
    cat.buscar_variantes("jean recto")
    cat.buscar_variantes("jean recto")
    cat.buscar_variantes("jean recto")
    assert fetcher.calls == 2


def test_fuente_se_recupera_tras_caida():
    cat, fetcher, reloj = build()
    cat.buscar_variantes("jean recto")
    fetcher.fail = True
    reloj.now = 120.0
    cat.buscar_variantes("jean recto")
    fetcher.fail = False
    reloj.now = 200.0
    cat.buscar_variantes("jean recto")
    assert fetcher.calls == 3


def _csv_categorias() -> str:
    filas = [
        "Pollera tubo,negro,M,5,12000,Polleras,x,",
        "Pollera mini,azul,M,5,9000,Polleras,x,",
        "Blazer clasico,negro,M,5,30000,Blazers,x,",
        "Campera pu,marron,M,5,40000,Camperas,x,",
    ]
    return HEADER + "\n".join(filas) + "\n"


@pytest.mark.parametrize("pedido", ["Polleras", "pollera", "POLLERAS", "polleras "])
def test_listar_categoria_tolerante(pedido):
    cat, _, _ = build(_csv_categorias())
    assert {v.modelo for v in cat.listar_variantes(pedido)} == {"Pollera tubo", "Pollera mini"}


def test_listar_categoria_con_tildes_y_singular():
    cat, _, _ = build(HEADER + "Vestido largo,rojo,M,5,1000,Vestidos fiesta,x,\n")
    assert len(cat.listar_variantes("vestido fiesta")) == 1
    assert len(cat.listar_variantes("VESTIDOS FIESTA")) == 1
    cat2, _, _ = build(HEADER + "Camison largo,rojo,M,5,1000,Camisón,x,\n")
    assert len(cat2.listar_variantes("camison")) == 1


def test_listar_categoria_inexistente_devuelve_vacio():
    cat, _, _ = build(_csv_categorias())
    assert cat.listar_variantes("zapatos") == []


def test_listar_sin_categoria_devuelve_todo():
    cat, _, _ = build(_csv_categorias())
    assert len(cat.listar_variantes()) == 4
    assert len(cat.listar_variantes(None)) == 4


def test_listar_fuente_caida_sin_cache():
    cat, fetcher, _ = build(_csv_categorias())
    fetcher.fail = True
    with pytest.raises(FuenteNoDisponible):
        cat.listar_variantes()


def test_listar_fuente_caida_con_cache():
    cat, fetcher, reloj = build(_csv_categorias())
    assert len(cat.listar_variantes()) == 4
    fetcher.fail = True
    reloj.now = 1000.0
    assert len(cat.listar_variantes("polleras")) == 2


def _csv_polleras() -> str:
    return HEADER + (
        "Pollera mini engomado,Negro,U,3,5000,polleras,x,\n"
        "Pollera mini engomado,Beige,U,2,5000,polleras,x,\n"
        "Pollera larga,Negro,U,1,6000,polleras,x,\n"
        "Pollera larga,Rojo,U,1,6000,polleras,x,\n"
    )


def test_ac1_color_en_medio_del_nombre_encuentra_el_modelo():
    cat, _, _ = build(_csv_polleras())
    encontradas = cat.buscar_variantes("pollera negra engomado")
    assert [(v.modelo, v.color) for v in encontradas] == [("Pollera mini engomado", "negro")]


def test_ac1_color_al_final_filtra_por_color():
    cat, _, _ = build(_csv_polleras())
    encontradas = cat.buscar_variantes("pollera mini engomado negro")
    assert [(v.modelo, v.color) for v in encontradas] == [("Pollera mini engomado", "negro")]


def test_ac1_color_inexistente_en_el_modelo_devuelve_vacio():
    cat, _, _ = build(_csv_polleras())
    assert cat.buscar_variantes("pollera engomado rojo") == []


def test_ac1_sin_color_en_la_consulta_no_filtra():
    cat, _, _ = build(_csv_polleras())
    assert len(cat.buscar_variantes("pollera mini engomado")) == 2


def test_ac2_parametro_color_compara_por_raiz():
    cat, _, _ = build(_csv_polleras())
    assert [v.color for v in cat.buscar_variantes("pollera mini engomado", color="negra")] == ["negro"]
    assert [v.color for v in cat.buscar_variantes("pollera mini engomado", color="Beiges")] == ["beige"]


def test_colores_se_normalizan_a_minuscula():
    texto = HEADER + "Remera,Bordó Intenso,M,3,1000,Remeras,desc,\nRemera,NEGRO,M,2,1000,Remeras,desc,\n"
    cat, _, _ = build(texto)
    colores = {v.color for v in cat.buscar_variantes("remera")}
    assert colores == {"bordó intenso", "negro"}
