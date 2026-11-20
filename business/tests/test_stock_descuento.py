import json

import pytest

from business.catalogo.fuente import FuenteNoDisponible, ItemStock, Variante
from business.catalogo.memoria import CatalogoMemoria
from business.catalogo.sheet import SheetCatalogo
from business.catalogo.webhook import WebhookEscritor

HEADER = "modelo,color,talle,unidades,precio,categoria,descripcion,foto_url\n"


def variante(unidades: int = 10) -> Variante:
    return Variante(modelo="Remera", color="Negro", talle="M", unidades=unidades, precio=1000, categoria="Remeras", descripcion="x")


def item(cantidad: int = 3) -> ItemStock:
    return ItemStock(modelo="Remera", color="Negro", talle="M", cantidad=cantidad)


def test_item_rejects_non_positive_quantity():
    with pytest.raises(ValueError):
        item(0)


def test_memoria_decrements_and_reports():
    fuente = CatalogoMemoria([variante(10)])
    resultado = fuente.descontar_stock([item(3)])
    assert resultado.completo and resultado.aplicados == [item(3)]
    assert fuente.buscar_variantes("Remera")[0].unidades == 7


def test_memoria_insufficient_is_faltante_and_untouched():
    fuente = CatalogoMemoria([variante(2)])
    resultado = fuente.descontar_stock([item(3)])
    assert not resultado.completo and resultado.faltantes == [item(3)]
    assert fuente.buscar_variantes("Remera")[0].unidades == 2


def test_memoria_unknown_variant_is_faltante():
    fuente = CatalogoMemoria([variante()])
    resultado = fuente.descontar_stock([ItemStock(modelo="Buzo", color="Rojo", talle="L", cantidad=1)])
    assert len(resultado.faltantes) == 1


def test_webhook_posts_token_and_items_and_parses_response():
    vistos = []

    def post(url: str, cuerpo: bytes) -> str:
        vistos.append((url, json.loads(cuerpo)))
        return json.dumps({"ok": True, "aplicados": [item(3).model_dump()], "faltantes": []})

    resultado = WebhookEscritor("https://x/exec", "tok", post).descontar([item(3)])
    assert resultado.completo
    assert vistos[0][0] == "https://x/exec"
    assert vistos[0][1]["token"] == "tok"
    assert vistos[0][1]["items"] == [item(3).model_dump()]


@pytest.mark.parametrize("respuesta", ["no es json", json.dumps({"ok": False}), json.dumps([1]), json.dumps({"ok": True, "aplicados": [{"x": 1}]})])
def test_webhook_bad_response_raises_fuente_no_disponible(respuesta):
    with pytest.raises(FuenteNoDisponible):
        WebhookEscritor("u", "t", lambda url, cuerpo: respuesta).descontar([item()])


def test_webhook_network_error_raises_fuente_no_disponible():
    def post(url: str, cuerpo: bytes) -> str:
        raise OSError("caido")

    with pytest.raises(FuenteNoDisponible):
        WebhookEscritor("u", "t", post).descontar([item()])


def test_sheet_without_writer_raises():
    catalogo = SheetCatalogo("u", fetch=lambda url: HEADER)
    with pytest.raises(FuenteNoDisponible):
        catalogo.descontar_stock([item()])


def test_sheet_write_invalidates_cache():
    llamadas = []

    def fetch(url: str) -> str:
        llamadas.append(url)
        return HEADER + "Remera,Negro,M,10,1000,Remeras,x,\n"

    class Escritor:
        def descontar(self, items):
            from business.catalogo.fuente import ResultadoStock

            return ResultadoStock(aplicados=items)

    catalogo = SheetCatalogo("u", fetch=fetch, escritor=Escritor())
    catalogo.listar_variantes()
    catalogo.listar_variantes()
    assert len(llamadas) == 1
    catalogo.descontar_stock([item()])
    catalogo.listar_variantes()
    assert len(llamadas) == 2
