from modamayor.agent.prompt import build_system_prompt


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


def test_el_saludo_menciona_pedidos():
    assert "pedidos" in build_system_prompt(None, with_pedidos=True).lower()


def test_sin_pedidos_el_prompt_no_menciona_la_tool():
    assert "armar_borrador_pedido" not in build_system_prompt(None).lower()
