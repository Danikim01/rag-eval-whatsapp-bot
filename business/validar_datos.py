import argparse
import csv
import io
import sys
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import ValidationError

from business.catalogo.fotos import DatosInvalidos, parse_fotos_csv
from business.catalogo.fuente import Variante
from business.catalogo.sheet import _parse_fila
from business.catalogo.validador import validar
from business.tenant import load_tenant

HEAD_TIMEOUT_SECONDS = 10
EXTENSIONES = {".png", ".jpg", ".jpeg", ".webp"}


def _head_http(url: str) -> str:
    request = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(request, timeout=HEAD_TIMEOUT_SECONDS) as response:
        return response.headers.get_content_type()


def _leer_catalogo(texto: str) -> tuple[list[Variante], list[str]]:
    variantes: list[Variante] = []
    errores: list[str] = []
    for numero, fila in enumerate(csv.DictReader(io.StringIO(texto)), start=2):
        variante = _parse_fila(fila)
        if variante is None or not variante.modelo:
            errores.append(f"catalogo fila {numero}: fila invalida")
        else:
            variantes.append(variante)
    return variantes, errores


def main(argv: Sequence[str] | None = None, head: Callable[[str], str] = _head_http) -> int:
    parser = argparse.ArgumentParser(prog="python -m business.validar_datos")
    parser.add_argument("--catalogo", default=None)
    parser.add_argument("--fotos", default=None)
    parser.add_argument("--carpeta")
    parser.add_argument("--red", action="store_true")
    args = parser.parse_args(argv)
    tenant = load_tenant()
    args.catalogo = args.catalogo or str(tenant.catalogo_csv)
    args.fotos = args.fotos or str(tenant.fotos_csv)

    variantes, errores = _leer_catalogo(Path(args.catalogo).read_text(encoding="utf-8"))
    try:
        fotos = parse_fotos_csv(Path(args.fotos).read_text(encoding="utf-8"))
    except DatosInvalidos as exc:
        errores.append(f"fotos {exc}")
        fotos = []

    reporte = validar(variantes, fotos)
    errores += reporte.errores

    if args.carpeta:
        en_carpeta = {
            p.name for p in Path(args.carpeta).iterdir() if p.suffix.lower() in EXTENSIONES
        }
        en_hoja = {f.archivo for f in fotos}
        errores += [f"archivo en la hoja y no en la carpeta: {a}" for a in sorted(en_hoja - en_carpeta)]
        errores += [f"archivo en la carpeta y no en la hoja: {a}" for a in sorted(en_carpeta - en_hoja)]

    if args.red:
        for foto in fotos:
            try:
                tipo = head(foto.url)
            except Exception as exc:
                errores.append(f"red {foto.url}: {exc}")
                continue
            if not tipo.startswith("image/"):
                errores.append(f"red {foto.url}: content-type {tipo}, se esperaba image/*")

    if errores:
        print(f"{len(errores)} errores:")
        for error in errores:
            print(f"- {error}")
        return 1
    print("datos ok")
    for clave, valor in reporte.cobertura.items():
        print(f"{clave}: {valor}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
