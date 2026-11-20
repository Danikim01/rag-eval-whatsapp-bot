import argparse
import csv
import io
import re
import sys
from pathlib import Path

from modamayor.catalogo.sheet import normalizar

CABECERA = ["modelo_id", "modelo", "color", "talle", "unidades", "precio", "categoria", "subcategoria", "descripcion", "foto_url"]
_CATEGORIAS = {"pantalon": "pantalones", "blazer": "blazers", "campera": "camperas", "pollera": "polleras"}


def _talles(texto: str) -> list[str]:
    salida: list[str] = []
    for parte in re.split(r"[,;]", texto):
        parte = parte.strip()
        rango = re.fullmatch(r"[Tt](\d+)\s*-\s*[Tt]?(\d+)", parte)
        if rango:
            salida += [f"T{n}" for n in range(int(rango.group(1)), int(rango.group(2)) + 1)]
        elif parte:
            salida.append(parte.upper() if re.fullmatch(r"[Tt]\d+", parte) else parte)
    return salida


def _monto(texto: str) -> int:
    return int(re.sub(r"\D", "", texto))


def _precios(textos: list[str], talles: list[str]) -> dict[str, int]:
    precios: dict[str, int] = {}
    for texto in textos:
        coincidencia = re.match(r"\s*(?:([Tt]\d+(?:\s*-\s*[Tt]?\d+)?(?:\s*,\s*[Tt]\d+)*)\s+)?\$\s*([\d.]+)", texto)
        if not coincidencia:
            continue
        alcance = _talles(coincidencia.group(1)) if coincidencia.group(1) else talles
        for talle in alcance:
            precios[talle] = _monto(coincidencia.group(2))
    return precios


def _categoria(modelo: str) -> str:
    return _CATEGORIAS.get(normalizar(modelo).split(" ")[0], "")


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalizar(texto)).strip("-")


def _capitalizar(texto: str) -> str:
    texto = texto.strip()
    return texto[:1].upper() + texto[1:]


def _bloques(texto: str) -> list[dict]:
    bloques: list[dict] = []
    for fila in list(csv.reader(io.StringIO(texto)))[1:]:
        fila = fila + [""] * (12 - len(fila))
        if fila[0].strip():
            bloques.append(
                {
                    "modelo": _capitalizar(fila[0]),
                    "colores": [_capitalizar(c) for c in fila[2].split(",") if c.strip()],
                    "tela": fila[4].strip(),
                    "talles": _talles(fila[5]),
                    "precios": [fila[6]],
                    "descripcion": fila[7].strip(),
                    "foto": fila[11].strip(),
                }
            )
        elif bloques and fila[6].strip():
            bloques[-1]["precios"].append(fila[6])
    return bloques


def convertir(texto: str, unidades: int, fotos: dict[str, str] | None = None) -> str:
    mapa = {normalizar(k): v for k, v in (fotos or {}).items()}
    bloques = _bloques(texto)
    repetidos = {n for n in (normalizar(b["modelo"]) for b in bloques) if sum(normalizar(x["modelo"]) == n for x in bloques) > 1}
    salida = io.StringIO()
    writer = csv.writer(salida, lineterminator="\n")
    writer.writerow(CABECERA)
    for b in bloques:
        modelo = b["modelo"]
        if normalizar(modelo) in repetidos and b["tela"]:
            modelo = f"{modelo} {b['tela']}"
        foto = mapa.get(normalizar(modelo)) or mapa.get(normalizar(b["modelo"])) or ""
        precios = _precios(b["precios"], b["talles"])
        for color in b["colores"]:
            for talle in b["talles"]:
                if talle not in precios:
                    continue
                writer.writerow(
                    [_slug(modelo), modelo, color, talle, unidades, precios[talle], _categoria(modelo), _slug(b["tela"]), b["descripcion"], foto]
                )
    return salida.getvalue()


def _leer_fotos(ruta: Path) -> dict[str, str]:
    with ruta.open(encoding="utf-8", newline="") as f:
        return {fila["modelo"]: fila["foto_url"] for fila in csv.DictReader(f)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convierte la hoja de productos al formato de catalogo del bot")
    parser.add_argument("entrada", type=Path)
    parser.add_argument("salida", type=Path)
    parser.add_argument("--unidades", type=int, required=True, help="Stock inicial por variante (placeholder hasta cargar el real)")
    parser.add_argument("--fotos", type=Path, help="CSV con columnas modelo,foto_url")
    args = parser.parse_args(argv)
    fotos = _leer_fotos(args.fotos) if args.fotos else None
    texto = convertir(args.entrada.read_text(encoding="utf-8"), args.unidades, fotos)
    args.salida.write_text(texto, encoding="utf-8")
    filas = max(texto.count("\n") - 1, 0)
    sin_foto = sorted({r["modelo"] for r in csv.DictReader(io.StringIO(texto)) if not r["foto_url"]})
    print(f"{filas} variantes escritas en {args.salida}", file=sys.stderr)
    if sin_foto:
        print("sin foto: " + ", ".join(sin_foto), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
