import re

from business.agent.media import MediaCollector
from business.agent.tools_producto import MostrarProductoArgs, build_mostrar_producto
from business.catalogo.fuente import FuenteNoDisponible, Variante
from business.respuesta import Imagen


def slug(texto):
    return texto.lower().replace(" ", "-")


def v(modelo, color, talle="M", unidades=5, foto="auto", precio=12000, modelo_id=None):
    if foto == "auto":
        foto = f"https://example.com/{modelo.split()[0].lower()}-{color}.jpg"
    return Variante(
        modelo_id=modelo_id or slug(modelo), modelo=modelo, color=color, talle=talle,
        unidades=unidades, precio=precio, categoria="x", descripcion="x", foto_url=foto,
    )


class HojaDeVariantes:
    def __init__(self, variantes):
        self.tabla = {}
        for x in variantes:
            if x.foto_url:
                self.tabla.setdefault((x.modelo_id, x.color.lower()), [x.foto_url])

    def fotos_de(self, modelo_id, color):
        if color is None:
            return [], False
        return list(self.tabla.get((modelo_id, color.lower()), [])), False


class FakeFuente:
    def __init__(self, variantes):
        self.variantes = variantes

    def buscar_variantes(self, modelo, color=None, talle=None):
        out = [x for x in self.variantes if modelo.lower() in x.modelo.lower()]
        if color:
            out = [x for x in out if x.color.lower() == color.lower()]
        return out


class Caida:
    def buscar_variantes(self, modelo, color=None, talle=None):
        raise FuenteNoDisponible("down")


def armar(variantes):
    collector = MediaCollector()
    return build_mostrar_producto(FakeFuente(variantes), collector, fotos=HojaDeVariantes(variantes)), collector


REMERAS = [
    v("Remera basica", "rojo", "S"),
    v("Remera basica", "rojo", "L"),
    v("Remera basica", "azul"),
    v("Remera basica", "negro", foto=None),
    v("Remera basica", "verde", unidades=0),
    v("Remera basica", "blanco"),
]


def test_collector_dedupe_y_tope():
    c = MediaCollector(max_items=2)
    assert c.agregar(Imagen("https://a/1.jpg", "a"))
    assert not c.agregar(Imagen("https://a/1.jpg", "a"))
    assert c.agregar(Imagen("https://a/2.jpg", "b"))
    assert not c.agregar(Imagen("https://a/3.jpg", "c"))
    assert [i.url for i in c.imagenes()] == ["https://a/1.jpg", "https://a/2.jpg"]


def test_color_con_stock_manda_solo_esa_foto_y_caption_del_codigo():
    t, c = armar(REMERAS)
    out = t.run({"items": [{"modelo": "Remera basica", "color": "rojo"}]})
    imgs = c.imagenes()
    assert len(imgs) == 1 and imgs[0].url.endswith("remera-rojo.jpg")
    assert "Remera basica" in imgs[0].caption and "rojo" in imgs[0].caption and "12000" in imgs[0].caption
    assert out


def test_talles_del_mismo_color_comparten_una_sola_foto():
    t, c = armar(REMERAS)
    t.run({"items": [{"modelo": "Remera basica", "color": "rojo"}]})
    assert len(c.imagenes()) == 1


def test_color_sin_stock_no_manda_foto_y_ofrece_colores_con_stock():
    t, c = armar(REMERAS)
    out = t.run({"items": [{"modelo": "Remera basica", "color": "verde"}]})
    assert c.imagenes() == ()
    assert "verde" in out and "rojo" in out and "azul" in out


def test_sin_color_con_varios_con_stock_manda_una_foto_por_color():
    t, c = armar(REMERAS)
    t.run({"items": [{"modelo": "Remera basica"}]})
    captions = " ".join(i.caption for i in c.imagenes())
    assert len(c.imagenes()) == 3
    for color in ("rojo", "azul", "blanco"):
        assert color in captions
    assert "verde" not in captions


def test_sin_color_con_un_solo_color_con_stock_manda_esa_foto():
    t, c = armar([v("Buzo gris", "gris"), v("Buzo gris", "negro", unidades=0)])
    t.run({"items": [{"modelo": "Buzo gris"}]})
    assert len(c.imagenes()) == 1


def test_dos_prendas_una_foto_por_prenda():
    t, c = armar([v("Remera basica", "rojo"), v("Jean recto", "azul")])
    t.run({"items": [{"modelo": "Remera basica", "color": "rojo"}, {"modelo": "Jean recto", "color": "azul"}]})
    assert len(c.imagenes()) == 2


def test_tope_de_tres_y_aviso_mostre_3_de_n():
    t, c = armar(REMERAS)
    out = t.run({"items": [
        {"modelo": "Remera basica", "color": "rojo"},
        {"modelo": "Remera basica", "color": "azul"},
        {"modelo": "Remera basica", "color": "blanco"},
    ]})
    assert len(c.imagenes()) == 3 and "mostré" not in out
    t2, c2 = armar(REMERAS + [v("Jean recto", "azul")])
    c2.agregar(Imagen("https://x/1.jpg", "1"))
    c2.agregar(Imagen("https://x/2.jpg", "2"))
    out2 = t2.run({"items": [
        {"modelo": "Remera basica", "color": "rojo"},
        {"modelo": "Remera basica", "color": "azul"},
        {"modelo": "Jean recto", "color": "azul"},
    ]})
    assert len(c2.imagenes()) == 3
    assert "mostré 3 de 5" in out2


def test_llamadas_repetidas_nunca_pasan_de_tres():
    t, c = armar(REMERAS)
    for color in ("rojo", "azul", "blanco", "rojo"):
        t.run({"items": [{"modelo": "Remera basica", "color": color}]})
    assert len(c.imagenes()) == 3


def test_modelo_ambiguo_devuelve_candidatos_sin_fotos():
    t, c = armar([v("Remera basica", "rojo"), v("Remera oversize", "rojo")])
    out = t.run({"items": [{"modelo": "Remera"}]})
    assert c.imagenes() == ()
    assert "Remera basica" in out and "Remera oversize" in out


def test_sin_foto_url_responde_texto_sin_error():
    t, c = armar(REMERAS)
    out = t.run({"items": [{"modelo": "Remera basica", "color": "negro"}]})
    assert c.imagenes() == () and out and "error" not in out.lower()


def test_modelo_inexistente():
    t, c = armar(REMERAS)
    out = t.run({"items": [{"modelo": "Zapatillas"}]})
    assert c.imagenes() == () and "Zapatillas" in out


def test_fuente_caida_no_rompe():
    c = MediaCollector()
    t = build_mostrar_producto(Caida(), c)
    out = t.run({"items": [{"modelo": "Remera"}]})
    assert c.imagenes() == () and out


def test_texto_sin_cantidades_de_stock():
    t, _ = armar([v("Remera basica", "rojo", "S", unidades=7), v("Remera basica", "azul", "M", unidades=13)])
    out = t.run({"items": [{"modelo": "Remera basica"}]})
    assert not re.search(r"\b(7|13|20)\b", out)
    assert "unidades" not in out.lower()


def test_validacion_items_vacios_y_de_mas():
    t, _ = armar(REMERAS)
    assert "Error" in t.run({"items": []})
    assert "Error" in t.run({"items": [{"modelo": "a"}] * 4})
    assert "Error" in t.run({"items": [{"modelo": ""}]})


def test_el_modelo_no_puede_pasar_url_ni_caption():
    assert "foto_url" not in str(MostrarProductoArgs.model_json_schema())
    assert "caption" not in str(MostrarProductoArgs.model_json_schema())


POLLERAS = [
    v("Pollera tubo", "Negro"),
    v("Pollera tubo", "Beige"),
    v("Pollera tubo", "Marino"),
]


def test_color_en_femenino_o_plural_matchea_el_del_catalogo():
    for pedido in ("negra", "NEGRO", "negros", "Negras"):
        t, c = armar(POLLERAS)
        t.run({"items": [{"modelo": "Pollera tubo", "color": pedido}]})
        assert [i.caption for i in c.imagenes()] == ["Pollera tubo Negro - $12000"], pedido


def test_color_inexistente_sigue_sin_foto():
    t, c = armar(POLLERAS)
    out = t.run({"items": [{"modelo": "Pollera tubo", "color": "rosa"}]})
    assert not c.imagenes() and "Beige" in out


def test_todos_los_colores_manda_una_foto_por_color_con_tope():
    t, c = armar(POLLERAS + [v("Pollera tubo", "Rojo")])
    out = t.run({"items": [{"modelo": "Pollera tubo", "color": "todos"}]})
    assert len(c.imagenes()) == 3 and "mostré 3 de 4" in out


def test_sin_color_y_fotos_distintas_manda_una_por_color():
    t, c = armar(POLLERAS)
    t.run({"items": [{"modelo": "Pollera tubo"}]})
    assert len(c.imagenes()) == len(POLLERAS)


from business.agent.fotos_enviadas import FotosEnviadas


class FakeFotos:
    def __init__(self, tabla):
        self.tabla = tabla

    def fotos_de(self, modelo, color):
        return self.tabla.get((modelo, color), ([], False))


def armar_con_fotos(variantes, tabla, enviadas=None, conversacion="c1"):
    collector = MediaCollector()
    tool = build_mostrar_producto(
        FakeFuente(variantes), collector, fotos=FakeFotos(tabla), enviadas=enviadas, conversacion=conversacion
    )
    return tool, collector


BLAZERS = [v("Blazer", "Beige"), v("Blazer", "Negro")]
B1, B2, B3 = ("https://x.test/b%d.jpg" % i for i in (1, 2, 3))


def test_n_fotos_del_color_se_envian_con_epigrafe_solo_en_la_primera():
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Beige"): ([B1, B2, B3], False)})
    out = t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert [i.url for i in c.imagenes()] == [B1, B2, B3]
    assert c.imagenes()[0].caption == "Blazer Beige - $12000"
    assert c.imagenes()[1].caption == ""
    assert "3 fotos" in out


def test_cada_color_usa_sus_propias_fotos():
    tabla = {("blazer", "Beige"): ([B1], False), ("blazer", "Negro"): ([B2], False)}
    t, c = armar_con_fotos(BLAZERS, tabla)
    t.run({"items": [{"modelo": "Blazer", "color": "todos"}]})
    assert [i.url for i in c.imagenes()] == [B1, B2]


def test_color_sin_fotos_propias_envia_referencia_y_lo_aclara():
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Negro"): ([B1], True)})
    out = t.run({"items": [{"modelo": "Blazer", "color": "negro"}]})
    assert [i.url for i in c.imagenes()] == [B1]
    assert "referencia" in out.lower()
    assert "referencia" in c.imagenes()[0].caption.lower()


def test_sin_fotos_en_la_hoja_no_usa_la_foto_de_la_variante_y_responde_texto():
    t, c = armar_con_fotos(BLAZERS, {})
    out = t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert c.imagenes() == ()
    assert "no tiene foto cargada" in out


CHUPINES = [
    v("Pantalon chupin bengalina", "Marino", modelo_id="chupin-bengalina"),
    v("Pantalon chupin pasacinto", "Beige", modelo_id="chupin-pasacinto"),
]


def test_la_hoja_se_consulta_por_modelo_id_y_no_por_nombre():
    tabla = {
        ("chupin-bengalina", "Marino"): ([B1, B2], False),
        ("chupin-pasacinto", "Beige"): ([B3], False),
    }
    t, c = armar_con_fotos(CHUPINES, tabla)
    t.run({"items": [{"modelo": "Pantalon chupin bengalina", "color": "marino"}]})
    assert [i.url for i in c.imagenes()] == [B1, B2]
    assert c.imagenes()[0].caption == "Pantalon chupin bengalina Marino - $12000"


def test_modelo_de_un_solo_color_sin_pedir_color_manda_sus_fotos():
    tabla = {("chupin-pasacinto", "Beige"): ([B3], False)}
    t, c = armar_con_fotos(CHUPINES, tabla)
    t.run({"items": [{"modelo": "Pantalon chupin pasacinto"}]})
    assert [i.url for i in c.imagenes()] == [B3]


def test_color_que_el_modelo_no_tiene_no_envia_fotos_de_otro_modelo():
    tabla = {("chupin-pasacinto", "Beige"): ([B3], False)}
    t, c = armar_con_fotos(CHUPINES, tabla)
    out = t.run({"items": [{"modelo": "Pantalon chupin pasacinto", "color": "marino"}]})
    assert c.imagenes() == ()
    assert "no viene en color marino" in out


def test_no_reenvia_fotos_ya_enviadas_y_lo_dice():
    enviadas = FotosEnviadas(clock=lambda: 0.0)
    tabla = {("blazer", "Beige"): ([B1, B2], False)}
    t, c = armar_con_fotos(BLAZERS, tabla, enviadas)
    t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    t2, c2 = armar_con_fotos(BLAZERS, tabla, enviadas)
    out = t2.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert c2.imagenes() == ()
    assert "ya" in out.lower() and "enviaron" in out.lower()


def test_envia_solo_las_pendientes_y_registra():
    enviadas = FotosEnviadas(clock=lambda: 0.0)
    enviadas.registrar("c1", "Blazer", "Beige", [B1])
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Beige"): ([B1, B2], False)}, enviadas)
    t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert [i.url for i in c.imagenes()] == [B2]
    assert enviadas.pendientes("c1", "Blazer", "Beige", [B1, B2]) == []


def test_otra_conversacion_recibe_las_fotos():
    enviadas = FotosEnviadas(clock=lambda: 0.0)
    tabla = {("blazer", "Beige"): ([B1], False)}
    t, _ = armar_con_fotos(BLAZERS, tabla, enviadas, "c1")
    t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    t2, c2 = armar_con_fotos(BLAZERS, tabla, enviadas, "c2")
    t2.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert [i.url for i in c2.imagenes()] == [B1]


def test_fotos_descartadas_por_el_tope_no_se_registran_como_enviadas():
    enviadas = FotosEnviadas(clock=lambda: 0.0)
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Beige"): ([B1, B2, B3, "https://x.test/b4.jpg"], False)}, enviadas)
    t.run({"items": [{"modelo": "Blazer", "color": "beige"}]})
    assert len(c.imagenes()) == 3
    assert enviadas.pendientes("c1", "Blazer", "Beige", ["https://x.test/b4.jpg"]) == ["https://x.test/b4.jpg"]


def test_sin_color_con_varios_colores_envia_la_primera_foto_de_cada_color():
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Beige"): ([B1, B2], False), ("blazer", "Negro"): ([B3], False)})
    t.run({"items": [{"modelo": "Blazer"}]})
    assert [i.url for i in c.imagenes()] == [B1, B3]
    assert [i.caption for i in c.imagenes()] == ["Blazer Beige - $12000", "Blazer Negro - $12000"]


def test_sin_color_con_varios_colores_y_uno_sin_foto_manda_el_otro():
    t, c = armar_con_fotos(BLAZERS, {("blazer", "Negro"): ([B3], False)})
    out = t.run({"items": [{"modelo": "Blazer"}]})
    assert [i.url for i in c.imagenes()] == [B3]
    assert "Beige" in out and "no tiene foto" in out


def _mensaje(enviadas, tabla, modelo, color):
    tool, collector = armar_con_fotos([v("Blazer", "Beige"), v("Camisa", "Blanca")], tabla, enviadas)
    out = tool.run({"items": [{"modelo": modelo, "color": color}]})
    return out, collector


def test_tope_de_6_fotos_en_10_minutos_corta_y_avisa():
    enviadas = FotosEnviadas()
    tabla = {
        ("blazer", "Beige"): ([f"https://x.test/b{i}.jpg" for i in range(3)], False),
        ("camisa", "Blanca"): ([f"https://x.test/c{i}.jpg" for i in range(3)], False),
    }
    _, c1 = _mensaje(enviadas, tabla, "Blazer", "Beige")
    _, c2 = _mensaje(enviadas, tabla, "Camisa", "Blanca")
    assert len(c1.imagenes()) == 3 and len(c2.imagenes()) == 3
    assert enviadas.cupo("c1") == 0
    tabla[("blazer", "Beige")] = ([f"https://x.test/n{i}.jpg" for i in range(2)], False)
    out, c3 = _mensaje(enviadas, tabla, "Blazer", "Beige")
    assert not c3.imagenes()
    assert "limite" in out.lower()


def test_cupo_parcial_recorta_las_fotos_pendientes():
    enviadas = FotosEnviadas()
    enviadas.registrar("c1", "Otra", None, [f"https://x.test/o{i}.jpg" for i in range(5)])
    tabla = {("blazer", "Beige"): ([f"https://x.test/b{i}.jpg" for i in range(3)], False)}
    out, c = _mensaje(enviadas, tabla, "Blazer", "Beige")
    assert len(c.imagenes()) == 1
    assert "1 fotos" in out
    assert enviadas.cupo("c1") == 0


CAMPERAS = [
    v("Campera cuello redondo bengalina", "Negro"),
    v("Campera cuello redondo bengalina", "Beige"),
    v("Campera cuello redondo engomado", "Negro"),
]


def test_color_que_es_parte_del_nombre_del_modelo_se_une_al_modelo():
    t, c = armar(CAMPERAS)
    out = t.run({"items": [{"modelo": "Campera cuello redondo", "color": "bengalina"}]})
    captions = [i.caption for i in c.imagenes()]
    assert len(captions) == 2
    assert all("bengalina" in x.lower() for x in captions)
    assert any("Negro" in x for x in captions) and any("Beige" in x for x in captions)


def test_color_inexistente_responde_directivo_sin_derivar():
    t, c = armar(CAMPERAS)
    out = t.run({"items": [{"modelo": "Campera cuello redondo bengalina", "color": "morado"}]})
    assert not c.imagenes()
    assert "no viene en color morado" in out and "Preguntale al cliente" in out


PRENDAS_MARINO = [
    v("Campera cuello redondo bengalina", "Marino"),
    v("Campera cuello redondo bengalina", "Negro"),
    v("Pollera tubo", "Marino"),
    v("Pollera tubo", "Negro"),
]


def test_color_unico_dicho_en_un_item_se_aplica_a_los_items_sin_color():
    t, c = armar(PRENDAS_MARINO)
    out = t.run({"items": [
        {"modelo": "Campera cuello redondo", "color": "bengalina"},
        {"modelo": "Pollera tubo", "color": "marino"},
    ]})
    urls = [i.url for i in c.imagenes()]
    assert len(urls) == 2
    assert "campera" in urls[0].lower() and "pollera" in urls[1].lower()
    assert "Marino" in c.imagenes()[0].caption
    assert out.count("Se envia") == 2


def test_colores_distintos_entre_items_no_se_propagan():
    t, c = armar(PRENDAS_MARINO)
    out = t.run({"items": [
        {"modelo": "Campera cuello redondo bengalina"},
        {"modelo": "Pollera tubo", "color": "marino"},
        {"modelo": "Pollera tubo", "color": "negro"},
    ]})
    captions = [i.caption for i in c.imagenes()]
    assert any("Campera" in x and "Marino" in x for x in captions)
    assert any("Campera" in x and "Negro" in x for x in captions)


def test_color_compartido_desambigua_modelo_que_solo_existe_en_ese_color():
    t, c = armar(PRENDAS_MARINO + [v("Campera cuello redondo engomado", "Negro")])
    t.run({"items": [
        {"modelo": "Campera cuello redondo"},
        {"modelo": "Pollera tubo", "color": "marino"},
    ]})
    assert len(c.imagenes()) == 2
    assert "bengalina" in c.imagenes()[0].caption


def test_color_que_nombra_otra_variante_de_la_familia_reemplaza_la_variante_equivocada():
    t, c = armar(PRENDAS_MARINO + [v("Campera cuello redondo engomado", "Negro")])
    t.run({"items": [
        {"modelo": "campera cuello redondo engomado", "color": "bengalina"},
        {"modelo": "pollera tubo", "color": "marino"},
    ]})
    assert len(c.imagenes()) == 2
    assert "bengalina" in c.imagenes()[0].caption


PANTALONES_CHUPIN = [
    v("Pantalon chupin bengalina", "Marino"),
    v("Pantalon chupin pasacinto", "Beige"),
    v("Pantalon chupin pasacinto", "Marino", unidades=0),
]


def llamar(variantes, modelo, color):
    tool, collector = armar(variantes)
    out = tool.fn(MostrarProductoArgs(items=[{"modelo": modelo, "color": color}]))
    return out, collector


def test_color_desambigua_entre_modelos():
    out, collector = llamar(PANTALONES_CHUPIN, "pantalon chupin", "beige")
    assert "pasacinto" in out and "Se envian" in out
    assert len(collector.imagenes()) == 1


def test_color_desambigua_ignorando_modelos_sin_stock_en_ese_color():
    out, collector = llamar(PANTALONES_CHUPIN, "pantalon chupin", "marino")
    assert "bengalina" in out and "Se envian" in out
    assert len(collector.imagenes()) == 1


def test_color_que_ningun_modelo_tiene_no_pregunta_cual():
    out, collector = llamar(PANTALONES_CHUPIN, "pantalon chupin", "negro")
    assert "no viene en color negro" in out
    assert "mas de un modelo" not in out
    assert len(collector.imagenes()) == 0


def test_color_compartido_por_varios_modelos_sigue_preguntando_cual():
    variantes = PANTALONES_CHUPIN + [v("Pantalon chupin tiro alto", "Marino")]
    out, collector = llamar(variantes, "pantalon chupin", "marino")
    assert "bengalina" in out and "tiro alto" in out and "mas de un modelo" in out
    assert "pasacinto" not in out
    assert len(collector.imagenes()) == 0


def test_color_inexistente_lista_los_colores_con_stock_y_no_los_modelos_como_colores():
    out, _ = llamar(PANTALONES_CHUPIN, "pantalon chupin", "negro")
    assert "Colores con stock:" in out
    assert "marino" in out.lower()
    assert "no son colores" in out


def test_modelo_inexistente_en_fotos_no_empuja_a_derivar():
    t, _ = armar_con_fotos(BLAZERS, {}, FotosEnviadas(clock=lambda: 0.0))
    out = t.run({"items": [{"modelo": "pantalon recto"}]})
    assert "derivar" not in out.lower()
    assert "no lo tenemos" in out.lower()


class FuentePorTokens(FakeFuente):
    def buscar_variantes(self, modelo, color=None, talle=None):
        tokens = modelo.lower().split()
        out = [x for x in self.variantes if all(t in f"{x.modelo} {x.color}".lower() for t in tokens)]
        if color:
            out = [x for x in out if x.color.lower() == color.lower()]
        return out


def test_color_inventado_para_un_modelo_unico_no_se_pega_a_otro_modelo():
    variantes = [
        v("Pollera tubo bengalina", "marino"),
        v("Pollera mini bengalina", "negro"),
        v("Pollera mini engomado", "negro"),
    ]
    collector = MediaCollector()
    t = build_mostrar_producto(FuentePorTokens(variantes), collector, fotos=HojaDeVariantes(variantes))
    out = t.run({"items": [{"modelo": "pollera tubo bengalina", "color": "negro"}]})
    assert "mini" not in out
    assert "marino" in out
    assert collector.imagenes() == ()


def test_color_inventado_que_el_cliente_no_dijo_se_ignora():
    variantes = [v("Pollera tubo bengalina", "Marino")]
    collector = MediaCollector()
    t = build_mostrar_producto(
        FakeFuente(variantes), collector, fotos=HojaDeVariantes(variantes),
        pregunta="Tenes fotos de la pollera tubo bengalina?",
    )
    t.run({"items": [{"modelo": "pollera tubo bengalina", "color": "negro"}]})
    assert len(collector.imagenes()) == 1


def test_color_que_el_cliente_si_dijo_se_respeta():
    variantes = [v("Pollera tubo bengalina", "Marino")]
    collector = MediaCollector()
    t = build_mostrar_producto(
        FakeFuente(variantes), collector, fotos=HojaDeVariantes(variantes),
        pregunta="Tenes fotos de la pollera tubo bengalina negra?",
    )
    out = t.run({"items": [{"modelo": "pollera tubo bengalina", "color": "negro"}]})
    assert collector.imagenes() == ()
    assert "no viene en color negro" in out
