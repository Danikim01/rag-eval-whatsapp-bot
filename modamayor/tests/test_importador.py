import csv
import io

from modamayor.catalogo.sheet import parse_csv
from modamayor.importador import convertir

CABECERA = "PRODUCTO,,COLORES,,TELA,TALLES,PRECIOS,DESCRIPCIÓN,,,,IMAGEN DRIVE\n"


def _fuente(*filas: str) -> str:
    return CABECERA + "\n".join(filas) + "\n"


def _rows(texto: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(texto)))


def test_expands_colors_and_size_range_into_one_row_per_variant():
    out = convertir(_fuente('Blazer clásico,,"Negro, marino",,Sastrero,T1-T3,"$24.000",Desc,,,,'), unidades=5)
    rows = _rows(out)
    assert len(rows) == 6
    assert {(r["color"], r["talle"]) for r in rows} == {(c, f"T{n}") for c in ("Negro", "Marino") for n in (1, 2, 3)}
    assert all(r["precio"] == "24000" and r["unidades"] == "5" for r in rows)


def test_size_list_and_tiered_prices_from_continuation_rows():
    out = convertir(
        _fuente(
            'Pantalon,,Negro,,beng,"T2, T4, T6, T8",T2-T6 $14000,Desc,,,,',
            ",,,,,,T8 $15000,,,,,",
        ),
        unidades=1,
    )
    precios = {r["talle"]: r["precio"] for r in _rows(out)}
    assert precios == {"T2": "14000", "T4": "14000", "T6": "14000", "T8": "15000"}


def test_duplicate_model_names_are_disambiguated_by_fabric():
    out = convertir(
        _fuente(
            "Campera,,Negro,,bengalina,T1,$13.000,D1,,,,",
            "Campera,,Negro,,engomado,T1,$13.000,D2,,,,",
            "Pollera,,Negro,,bengalina,T1,$6.000,D3,,,,",
        ),
        unidades=1,
    )
    assert {r["modelo"] for r in _rows(out)} == {"Campera bengalina", "Campera engomado", "Pollera"}


def test_output_is_accepted_by_the_catalog_parser():
    out = convertir(_fuente("pollera mini,,Negro,,beng,T1-T2,$6.000,Desc,,,,"), unidades=3)
    variantes = parse_csv(out)
    assert len(variantes) == 2
    assert variantes[0].modelo == "Pollera mini" and variantes[0].categoria == "polleras"


def test_photos_are_mapped_by_model_name_ignoring_case_and_accents():
    out = convertir(
        _fuente("Pantalón chupin,,Negro,,beng,T1,$12000,Desc,,,,https://drive.google.com/drive/folders/x"),
        unidades=1,
        fotos={"pantalon CHUPIN": "https://cdn.example.com/p.jpg"},
    )
    assert _rows(out)[0]["foto_url"] == "https://cdn.example.com/p.jpg"


def test_drive_folder_links_are_never_used_as_photo():
    out = convertir(
        _fuente("Pantalon,,Negro,,beng,T1,$12000,Desc,,,,https://drive.google.com/drive/folders/x"), unidades=1
    )
    assert _rows(out)[0]["foto_url"] == ""


def test_genera_modelo_id_slug_y_subcategoria_por_tela():
    out = convertir(
        _fuente(
            "Pantalón chupin,,Negro,,bengalina,T1,$12000,D,,,,",
            "Pantalón chupin,,Beige,,pasacinto,T1,$12000,D,,,,",
        ),
        unidades=1,
    )
    filas = _rows(out)
    assert {r["modelo_id"] for r in filas} == {"pantalon-chupin-bengalina", "pantalon-chupin-pasacinto"}
    assert {r["subcategoria"] for r in filas} == {"bengalina", "pasacinto"}
    assert len(parse_csv(out)) == 2
    assert parse_csv(out)[0].modelo_id.startswith("pantalon-chupin-")
