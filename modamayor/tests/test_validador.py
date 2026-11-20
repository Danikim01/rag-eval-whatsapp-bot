from modamayor.catalogo.fotos import Foto
from modamayor.catalogo.fuente import Variante
from modamayor.catalogo.validador import validar


def variante(modelo_id="blazer", color="beige", unidades=5, talle="T1"):
    return Variante(
        modelo_id=modelo_id, modelo="Blazer", color=color, talle=talle,
        unidades=unidades, precio=100, categoria="blazers", descripcion="d",
    )


def foto(foto_id="blazer-beige-01", modelo_id="blazer", color="beige", orden=1, url=None):
    return Foto(
        foto_id=foto_id, modelo_id=modelo_id, color=color, orden=orden, archivo=f"{foto_id}.png",
        url=url or f"https://x.test/{foto_id}.jpg",
    )


def test_datos_consistentes_no_tienen_errores_y_reportan_cobertura():
    reporte = validar([variante(), variante(talle="T2")], [foto()])
    assert reporte.errores == []
    assert reporte.cobertura == {"modelos": 1, "pares": 1, "pares_con_foto": 1, "fotos": 1}


def test_par_con_stock_sin_foto():
    reporte = validar([variante(), variante(color="marino")], [foto()])
    assert any("marino" in e and "sin foto" in e for e in reporte.errores)


def test_par_sin_stock_no_exige_foto():
    reporte = validar([variante(), variante(color="marino", unidades=0)], [foto()])
    assert reporte.errores == []


def test_foto_con_modelo_id_inexistente():
    reporte = validar([variante()], [foto(), foto("x-beige-01", modelo_id="x")])
    assert any("modelo_id" in e and "x" in e for e in reporte.errores)


def test_foto_con_color_inexistente():
    reporte = validar([variante()], [foto(), foto("blazer-rojo-01", color="rojo")])
    assert any("rojo" in e and "color" in e for e in reporte.errores)


def test_color_con_grafia_distinta_sugiere_la_del_catalogo():
    reporte = validar([variante()], [foto(color="Beiges")])
    assert any("Beiges" in e and "beige" in e for e in reporte.errores)


def test_foto_id_duplicado():
    reporte = validar([variante()], [foto(), foto(url="https://x.test/otra.jpg")])
    assert any("foto_id duplicado" in e for e in reporte.errores)


def test_url_duplicada():
    reporte = validar(
        [variante()],
        [foto(), foto("blazer-beige-02", url="https://x.test/blazer-beige-01.jpg")],
    )
    assert any("url duplicada" in e for e in reporte.errores)


def test_variante_sin_modelo_id():
    reporte = validar([variante(modelo_id="")], [])
    assert any("sin modelo_id" in e for e in reporte.errores)


def test_orden_repetido_en_un_mismo_modelo_color():
    reporte = validar([variante()], [foto(), foto("blazer-beige-02")])
    assert any("orden 1 repetido" in e and "blazer" in e for e in reporte.errores)


def test_mismo_orden_en_colores_distintos_es_valido():
    reporte = validar(
        [variante(), variante(color="marino")],
        [foto(), foto("blazer-marino-01", color="marino")],
    )
    assert reporte.errores == []
