from business.estado import EstadoConversacion


def test_estado_vacio_no_renderiza():
    assert EstadoConversacion().render() == ""


def test_render_incluye_campos():
    estado = EstadoConversacion(
        modelo="Zapatilla Runner",
        colores=["negro", "blanco"],
        talles=["40", "41"],
        cantidad=3,
        modo="surtido",
    )
    texto = estado.render()
    assert "estado actual" in texto.lower()
    assert "Zapatilla Runner" in texto
    assert "negro" in texto and "blanco" in texto
    assert "40" in texto and "41" in texto
    assert "3" in texto
    assert "surtido" in texto


def test_render_omite_campos_vacios():
    texto = EstadoConversacion(modelo="Runner").render()
    assert "Runner" in texto
    assert "colores" not in texto.lower()
    assert "talles" not in texto.lower()
    assert "cantidad" not in texto.lower()


def test_render_linea_de_fotos_enviadas():
    texto = EstadoConversacion(modelo="Runner").render(modelos_con_fotos=["Runner", "Urban"])
    assert "fotos" in texto.lower()
    assert "Runner" in texto and "Urban" in texto


def test_render_sin_fotos_no_agrega_linea():
    assert "fotos" not in EstadoConversacion(modelo="Runner").render(modelos_con_fotos=[]).lower()


def test_estado_solo_con_fotos_no_es_vacio_para_render():
    assert EstadoConversacion().render(modelos_con_fotos=["Runner"]) == ""


def test_roundtrip_json():
    estado = EstadoConversacion(modelo="Runner", colores=["negro"], cantidad=2, updated_at=10.0)
    assert EstadoConversacion.model_validate_json(estado.model_dump_json()) == estado
