import pytest
import re

from business.agent.tools_stock import ConsultarStockArgs, build_consultar_stock, client_text
from business.catalogo.fuente import FuenteNoDisponible, Variante


def variante(modelo: str, color: str, talle: str, unidades: int) -> Variante:
    return Variante(
        modelo=modelo, color=color, talle=talle, unidades=unidades, precio=1000, categoria="remeras", descripcion="x"
    )


class FakeFuente:
    def __init__(self, variantes: list[Variante]):
        self.variantes = variantes

    def listar_variantes(self, categoria: str | None = None) -> list[Variante]:
        return list(self.variantes)

    def buscar_variantes(self, modelo: str, color: str | None = None, talle: str | None = None) -> list[Variante]:
        out = [v for v in self.variantes if modelo.lower() in v.modelo.lower()]
        if color:
            out = [v for v in out if v.color.lower() == color.lower()]
        if talle:
            out = [v for v in out if v.talle.lower() == talle.lower()]
        return out


class CaidaFuente:
    def buscar_variantes(self, modelo: str, color: str | None = None, talle: str | None = None) -> list[Variante]:
        raise FuenteNoDisponible("down")


def texto(salida: str) -> str:
    return client_text(salida) or salida


def tool(variantes: list[Variante]):
    return build_consultar_stock(FakeFuente(variantes))


def test_hay_when_quantity_within_stock():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    out = texto(t.run({"modelo": "Remera basica", "color": "negro", "talle": "M", "cantidad": 10}))
    assert out.startswith("Sí, hay stock para 10")


def test_no_hay_when_quantity_above_stock():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    out = texto(t.run({"modelo": "Remera basica", "color": "negro", "talle": "M", "cantidad": 20}))
    assert out.startswith("No, no hay stock para 20")


def test_exact_stock_quantity_is_hay():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    assert texto(t.run({"modelo": "Remera basica", "cantidad": 14})).startswith("Sí, hay stock")


def test_no_stock_number_leaks():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    for cantidad in (1, 10, 14, 15, 20, 500):
        out = t.run({"modelo": "Remera basica", "color": "negro", "talle": "M", "cantidad": cantidad})
        numbers = set(re.findall(r"\d+", out))
        assert numbers <= {str(cantidad)}


def test_missing_cantidad_asks_for_it_without_verdict():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    out = t.run({"modelo": "Remera basica"})
    assert "cuántas" in out.lower()
    assert "hay stock para" not in out.lower()


def test_cantidad_zero_and_above_limit_rejected():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    assert t.run({"modelo": "Remera basica", "cantidad": 0}).startswith("Error en los argumentos")
    assert t.run({"modelo": "Remera basica", "cantidad": 501}).startswith("Error en los argumentos")


def test_ambiguous_model_returns_names_only():
    t = tool([
        variante("Remera basica", "negro", "M", 14),
        variante("Remera oversize", "negro", "M", 33),
    ])
    out = t.run({"modelo": "remera", "cantidad": 5})
    assert "Remera basica" in out and "Remera oversize" in out
    assert not re.search(r"\b(14|33)\b", out)
    assert "Hay stock" not in out and "No hay stock" not in out


def test_unknown_model_not_found():
    t = tool([variante("Remera basica", "negro", "M", 14)])
    out = t.run({"modelo": "Campera", "cantidad": 5})
    assert "no se encontro" in out.lower()
    assert "no lo tenemos" in out
    assert "solo el nombre del modelo" in out


def test_source_down_returns_notice_without_raising():
    t = build_consultar_stock(CaidaFuente())
    out = t.run({"modelo": "Remera basica", "cantidad": 5})
    assert "no puedo consultar el stock" in out.lower()


def test_args_cantidad_is_optional_but_bounded():
    assert not ConsultarStockArgs.model_fields["cantidad"].is_required()


def multi():
    return tool([
        variante("Remera basica", "rojo", "S", 12),
        variante("Remera basica", "rojo", "M", 0),
        variante("Remera basica", "azul", "M", 20),
        variante("Remera basica", "azul", "L", 15),
    ])


def test_asks_color_first_when_several_colors():
    out = multi().run({"modelo": "Remera basica"})
    assert "color (opciones: azul, rojo)" in out
    assert "Hay stock" not in out


def test_lists_sizes_with_enough_stock_when_talle_missing():
    out = multi().run({"modelo": "Remera basica", "color": "azul", "cantidad": 16})
    assert "M (20)" in out and "L (15)" not in out


def test_lists_stock_per_size_when_no_cantidad():
    out = multi().run({"modelo": "Remera basica", "color": "azul"})
    assert "L: 15" in out and "M: 20" in out


def test_no_size_reaches_quantity():
    out = multi().run({"modelo": "Remera basica", "color": "azul", "cantidad": 50})
    assert "Ningún talle" in out and "M: 20" in out


def test_tela_in_color_field_is_ignored():
    t = tool([variante("Pantalon chupin bengalina", "Marino", "T1", 10), variante("Pantalon chupin bengalina", "Marino", "T2", 10)])
    out = t.run({"modelo": "Pantalon chupin", "color": "bengalina", "cantidad": 14})
    assert "no viene en color" not in out
    assert "Ningún talle" in out


def test_single_color_autofilled():
    t = tool([variante("Pantalon chupin", "Marino", "T1", 10), variante("Pantalon chupin", "Marino", "T2", 10)])
    out = t.run({"modelo": "Pantalon chupin", "cantidad": 5})
    assert "T1 (10)" in out and "T2 (10)" in out


def test_asks_color_only_when_talle_and_cantidad_given():
    out = multi().run({"modelo": "Remera basica", "talle": "M", "cantidad": 3})
    assert "color (opciones: azul, rojo)" in out
    assert "talle" not in out


def test_full_data_answers_verdict():
    assert texto(multi().run({"modelo": "Remera basica", "color": "azul", "talle": "M", "cantidad": 20})).startswith("Sí, hay stock")
    assert texto(multi().run({"modelo": "Remera basica", "color": "rojo", "talle": "M", "cantidad": 1})).startswith("No, no hay stock")


def test_missing_data_never_leaks_units():
    out = multi().run({"modelo": "Remera basica"})
    assert not re.search(r"\b(12|20|15)\b", out)


def test_color_not_offered_lists_colors():
    out = multi().run({"modelo": "Remera basica", "color": "verde", "cantidad": 2})
    assert "no viene en color verde" in out
    assert "azul, rojo" in out


def test_talle_not_offered_lists_talles_for_color():
    out = multi().run({"modelo": "Remera basica", "color": "rojo", "talle": "L", "cantidad": 2})
    assert "no viene en talle L" in out
    assert "M, S" in out


@pytest.mark.parametrize("vacio", ["null", "None", "none", "", "  ", "N/A", "undefined", "ninguno"])
def test_null_like_talle_is_treated_as_missing(vacio):
    out = multi().run({"modelo": "Remera basica", "color": "rojo", "talle": vacio})
    assert "no viene en talle" not in out
    assert "null" not in out.lower()


@pytest.mark.parametrize("vacio", ["null", "None", ""])
def test_null_like_color_is_treated_as_missing(vacio):
    out = multi().run({"modelo": "Remera basica", "color": vacio, "talle": "M", "cantidad": 1})
    assert "no viene en color" not in out


def test_single_variant_model_needs_only_cantidad():
    t = tool([variante("Campera", "verde", "M", 4)])
    assert t.run({"modelo": "Campera"}).count("color") == 0
    assert texto(t.run({"modelo": "Campera", "cantidad": 4})).startswith("Sí, hay stock")


def test_model_without_colors_ignores_color_and_does_not_ask_it():
    t = tool([variante("Medias", "", "U", 50)])
    assert texto(t.run({"modelo": "Medias", "color": "rojo", "cantidad": 10})).startswith("Sí, hay stock")
    assert "color" not in t.run({"modelo": "Medias"})


def test_ambiguous_model_also_asks_cantidad_when_missing():
    t = tool([variante("Remera basica", "negro", "M", 14), variante("Remera oversize", "negro", "M", 33)])
    assert "cuántas unidades" in t.run({"modelo": "remera"})
    assert "cuántas unidades" not in t.run({"modelo": "remera", "cantidad": 2})


def test_unexpected_source_error_is_handled_like_down():
    class Rota:
        def buscar_variantes(self, modelo, color=None, talle=None):
            raise RuntimeError("boom")

    out = build_consultar_stock(Rota()).run({"modelo": "Remera", "cantidad": 2})
    assert "no puedo consultar el stock" in out.lower()


def test_client_outcomes_carry_marker_and_are_clean():
    from business.agent.tools_stock import CLIENT_MARK, client_text

    out = multi().run({"modelo": "Remera basica"})
    assert out.startswith(CLIENT_MARK)
    text = client_text(out)
    assert text and "color" in text and "?" in text
    assert client_text("No se encontro 'x'") is None


def test_verdict_is_client_text_and_mentions_nothing_else():
    from business.agent.tools_stock import client_text

    si = client_text(multi().run({"modelo": "Remera basica", "color": "azul", "talle": "M", "cantidad": 20}))
    no = client_text(multi().run({"modelo": "Remera basica", "color": "rojo", "talle": "M", "cantidad": 1}))
    assert si.startswith("Sí") and "stock" in si
    assert no.startswith("No") and "stock" in no
    assert not re.search(r"persona|equipo|comercial|derivar", si + no, re.I)


def test_source_down_is_client_text():
    from business.agent.tools_stock import client_text

    text = client_text(build_consultar_stock(CaidaFuente()).run({"modelo": "Remera", "cantidad": 5}))
    assert text and "stock" in text.lower()


def test_question_disambiguates_model_when_llm_drops_a_word():
    t = build_consultar_stock(
        FakeFuente([variante("Remera basica", "negro", "M", 14), variante("Remera oversize", "negro", "M", 33)]),
        pregunta="Tenés remera básica en negro talle M? Quiero 3",
    )
    out = t.run({"modelo": "remera", "color": "negro", "talle": "M", "cantidad": 3})
    assert "Hay mas" not in out and "más de un modelo" not in out
    assert "Remera basica" in out


def test_is_stock_question():
    from business.agent.tools_stock import es_consulta_stock

    f = FakeFuente([variante("Remera basica", "negro", "M", 14)])
    assert es_consulta_stock("Tenés remera básica?", f)
    assert es_consulta_stock("hay stock?", f)
    assert not es_consulta_stock("Tienen envíos?", f)
    assert not es_consulta_stock("Cuanto sale la remera basica?", f)


def test_pregunta_de_medidas_tela_o_detalle_no_es_de_stock():
    from business.agent.tools_stock import es_consulta_stock

    f = FakeFuente([variante("Remera basica", "negro", "M", 14)])
    assert not es_consulta_stock("De que tela es la remera basica y que detalles tiene?", f)
    assert not es_consulta_stock("Que medidas tiene la remera basica?", f)
    assert not es_consulta_stock("Cuanto mide de cintura la remera basica?", f)
    assert not es_consulta_stock("Cuantos cm de largo tiene la remera basica?", f)
    assert es_consulta_stock("Tenés remera básica?", f)


def test_pedido_de_fotos_no_es_de_stock():
    from business.agent.tools_stock import es_consulta_stock

    f = FakeFuente([variante("Remera basica", "negro", "M", 14)])
    assert not es_consulta_stock("Tenes fotos de la remera basica?", f)
    assert not es_consulta_stock("Hay foto de la remera basica?", f)
    assert not es_consulta_stock("Me mandas imagenes de la remera basica?", f)


def test_modelo_inexistente_no_empuja_a_derivar():
    out = tool([variante("Remera basica", "negro", "M", 14)]).run({"modelo": "pantalon recto"})
    assert "derivar" not in out.lower()
    assert "no lo tenemos" in out.lower()


def test_talle_en_la_respuesta_lleva_prefijo_talle():
    out = multi().run({"modelo": "Remera basica", "color": "azul", "talle": "M"})
    assert "Remera basica azul talle M" in out


@pytest.mark.parametrize("pedido", ["1", "t1", "T1", "talle 1"])
def test_talle_numerico_se_resuelve_en_cualquier_formato(pedido):
    t = tool([variante("Blazer clasico", "beige", "T1", 5), variante("Blazer clasico", "beige", "T2", 5)])
    out = t.run({"modelo": "Blazer clasico", "color": "beige", "talle": pedido, "cantidad": 3})
    assert "Sí, hay stock para 3 unidades de Blazer clasico beige talle 1." in out


def test_surtido_when_total_reaches_quantity_but_no_single_size():
    t = tool([variante("Pantalon chupin", "Marino", "T1", 10), variante("Pantalon chupin", "Marino", "T2", 10)])
    out = t.run({"modelo": "Pantalon chupin", "cantidad": 15})
    assert "surtido" in out and "20" in out


@pytest.mark.parametrize("color", ["todos", "todas", "cualquiera", "todos los colores"])
def test_color_todos_cuenta_como_sin_color(color):
    t = tool([variante("Pollera tubo bengalina", "Marino", "T2", 5), variante("Pollera tubo bengalina", "Marino", "T4", 3)])
    out = texto(t.run({"modelo": "Pollera tubo bengalina", "color": color}))
    assert "no viene en color" not in out
    assert "T2: 5" in out


def test_color_pedido_inexistente_lista_colores_en_minuscula():
    t = tool([variante("Pollera tubo bengalina", "Marino", "T2", 5)])
    out = texto(t.run({"modelo": "Pollera tubo bengalina", "color": "rojo"}))
    assert "no viene en color rojo" in out
    assert "marino" in out and "Marino" not in out


def test_tela_pedida_que_el_modelo_no_tiene_no_matchea_otra_tela():
    t = tool(
        [
            variante("Pantalon chupin bengalina", "negro", "T3", 10),
            variante("Campera cuello redondo engomado", "negro", "T1", 5),
        ]
    )
    out = t.run({"modelo": "pantalon chupin engomado", "talle": "3"})
    assert client_text(out) is None
    assert "No se encontro" in out
    assert "10" not in out
