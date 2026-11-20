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
