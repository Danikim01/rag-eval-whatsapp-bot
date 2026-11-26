from business.agent.prompt import build_system_prompt


def test_greeting_rule_does_not_tell_the_model_to_refuse_orders():
    prompt = build_system_prompt(None).lower()
    assert "no tomás pedidos" not in prompt
    assert "aclará que no" not in prompt


def test_greeting_rule_avoids_repeating_the_intro():
    prompt = build_system_prompt(None).lower()
    assert "ya te presentaste" in prompt


def test_photo_rule_forbids_completing_the_model_with_words_the_client_did_not_say():
    prompt = build_system_prompt(None, with_stock=True).lower()
    assert "no agregues la tela" in prompt


def test_modelo_inexistente_se_aclara_sin_derivar():
    prompt = build_system_prompt(None, with_stock=True).lower()
    assert "no lo tenemos" in prompt


def test_ya_no_dice_que_la_confirmacion_la_hace_una_persona_sin_mas():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    assert "armar_borrador_pedido" in prompt
    assert "la confirmación la hace una persona del equipo" not in prompt


def test_el_modelo_no_confirma_el_pedido_el_cliente_si():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    assert "nunca confirmes" in prompt
    assert "el cliente confirma" in prompt


def test_pedidos_explica_uno_por_variante():
    prompt = build_system_prompt(None, with_pedidos=True)
    assert "uno_por_variante=true" in prompt
    assert "uno por talle y color" in prompt


def test_sin_pedidos_no_menciona_uno_por_variante():
    assert "uno_por_variante" not in build_system_prompt(None, with_stock=True)


def test_el_saludo_menciona_pedidos():
    assert "pedidos" in build_system_prompt(None, with_pedidos=True).lower()


def test_sin_pedidos_el_prompt_no_menciona_la_tool():
    assert "armar_borrador_pedido" not in build_system_prompt(None).lower()


def test_preguntas_por_tipos_o_modelos_de_una_categoria_llaman_listar_catalogo():
    prompt = build_system_prompt(None, with_stock=True).lower()
    assert "qué tipos" in prompt
    assert "nunca respondas que hay varios modelos" in prompt


def test_prohibe_inventar_tela_detalles_o_medidas():
    prompt = build_system_prompt(None).lower()
    assert "nunca inventes" in prompt
    assert "tela" in prompt and "medidas" in prompt


def test_no_repite_la_pregunta_de_cierre():
    prompt = build_system_prompt(None).lower()
    assert "pregunta de cierre" in prompt
    assert "una sola vez" in prompt


def test_normaliza_la_capitalizacion_de_colores():
    prompt = build_system_prompt(None).lower()
    assert "colores en minúscula" in prompt


def test_tono_amigable_en_vez_de_formal():
    prompt = build_system_prompt(None).lower()
    assert "cercano" in prompt
    assert "usted" in prompt


def test_medidas_solo_desde_consultar_medidas():
    prompt = build_system_prompt(None, with_stock=True, with_medidas=True).lower()
    assert "consultar_medidas" in prompt
    assert "no inventes" in prompt
    assert "derivar_a_humano" in prompt


def test_sin_medidas_el_prompt_no_menciona_la_tool():
    prompt = build_system_prompt(None, with_stock=True).lower()
    assert "consultar_medidas" not in prompt


def test_con_pedidos_un_pedido_no_se_deriva():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    assert "un pedido se deriva" not in prompt


def test_con_pedidos_color_sin_stock_no_deriva():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    assert "sin stock" in prompt and "no derives" in prompt


def test_con_pedidos_reconoce_la_jerga_de_compra():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    for verbo in ("separame", "sepárame", "agregame", "sumame", "anotame", "uno por talle y color"):
        assert verbo in prompt


def test_prompt_define_curva_y_borrador_vs_cerrado():
    prompt = build_system_prompt(None, with_pedidos=True).lower()
    assert "una unidad de cada talle" in prompt or "1 unidad de cada talle" in prompt
    assert "curva" in prompt
    assert "borrador" in prompt
    assert "definitivamente" in prompt
