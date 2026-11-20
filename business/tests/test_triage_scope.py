from business.triage import identity, build_triage_prompt, clarify_message


def test_identity_lists_address_and_location_as_answerable():
    assert "dirección y ubicación" in identity()
    assert "cómo llegar" in identity()


def test_identity_sends_personal_contacts_to_handoff_scope():
    assert "teléfonos o contactos personales" in identity()


def test_clarify_message_mentions_address():
    assert "dirección" in clarify_message()


def test_prompt_carries_identity():
    assert identity() in build_triage_prompt("La direccion", [])


def test_identity_lists_photos_and_catalog_as_answerable():
    assert "fotos de los modelos" in identity()
    assert "stock por color y talle" in identity()


def test_identity_sends_reservations_to_handoff_scope():
    assert "separar, reservar o apartar mercadería" in identity()
