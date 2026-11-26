from business.negocio import cargar_negocio


def test_each_blank_line_separated_block_becomes_a_chunk(tmp_path):
    archivo = tmp_path / "negocio.md"
    archivo.write_text("Horarios: lunes a viernes de 9 a 18.\n\nEnvios: por Correo Argentino.\n", encoding="utf-8")
    chunks = cargar_negocio(archivo)
    assert [c.text for c in chunks] == ["Horarios: lunes a viernes de 9 a 18.", "Envios: por Correo Argentino."]
    assert {c.source for c in chunks} == {"negocio"}
    assert len({c.id for c in chunks}) == 2


def test_missing_file_gives_no_chunks(tmp_path):
    assert cargar_negocio(tmp_path / "no_existe.md") == []


def test_blank_file_gives_no_chunks(tmp_path):
    archivo = tmp_path / "negocio.md"
    archivo.write_text("\n\n  \n", encoding="utf-8")
    assert cargar_negocio(archivo) == []
