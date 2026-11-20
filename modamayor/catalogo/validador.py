from collections import Counter, defaultdict

from pydantic import BaseModel, Field

from modamayor.catalogo.fotos import Foto
from modamayor.catalogo.fuente import Variante
from modamayor.catalogo.sheet import normalizar, raiz_color


class Reporte(BaseModel):
    errores: list[str] = Field(default_factory=list)
    cobertura: dict[str, int] = Field(default_factory=dict)


def _duplicados(valores: list[str]) -> list[str]:
    return [v for v, n in Counter(valores).items() if n > 1]


def validar(variantes: list[Variante], fotos: list[Foto]) -> Reporte:
    errores: list[str] = []
    colores: dict[str, dict[str, str]] = defaultdict(dict)
    con_stock: set[tuple[str, str]] = set()
    modelos_sin_id: set[str] = set()

    for v in variantes:
        if not v.modelo_id:
            if v.modelo not in modelos_sin_id:
                errores.append(f"modelo sin modelo_id: {v.modelo}")
                modelos_sin_id.add(v.modelo)
            continue
        colores[v.modelo_id].setdefault(normalizar(v.color), v.color)
        if v.unidades > 0:
            con_stock.add((v.modelo_id, normalizar(v.color)))

    for foto_id in _duplicados([f.foto_id for f in fotos]):
        errores.append(f"foto_id duplicado: {foto_id}")
    for url in _duplicados([f.url for f in fotos]):
        errores.append(f"url duplicada: {url}")

    con_foto: set[tuple[str, str]] = set()
    for f in fotos:
        if f.modelo_id not in colores:
            errores.append(f"foto {f.foto_id}: modelo_id inexistente en el catalogo: {f.modelo_id}")
            continue
        por_color = colores[f.modelo_id]
        if normalizar(f.color) in por_color:
            con_foto.add((f.modelo_id, normalizar(f.color)))
            continue
        parecido = next(
            (c for k, c in por_color.items() if raiz_color(k) == raiz_color(f.color)), None
        )
        if parecido:
            errores.append(
                f"foto {f.foto_id}: color '{f.color}' escrito distinto al catalogo, usar '{parecido}'"
            )
            con_foto.add((f.modelo_id, normalizar(parecido)))
        else:
            errores.append(f"foto {f.foto_id}: color '{f.color}' inexistente en {f.modelo_id}")

    for modelo_id, color in sorted(con_stock - con_foto):
        errores.append(f"{modelo_id} {colores[modelo_id][color]}: con stock y sin foto")

    ordenes = Counter((f.modelo_id, normalizar(f.color), f.orden) for f in fotos)
    for (modelo_id, color, orden), n in sorted(ordenes.items()):
        if n > 1:
            errores.append(f"{modelo_id} {color}: orden {orden} repetido en {n} fotos")

    pares = {(m, c) for m, por_color in colores.items() for c in por_color}
    cobertura = {
        "modelos": len(colores),
        "pares": len(pares),
        "pares_con_foto": len(pares & con_foto),
        "fotos": len(fotos),
    }
    return Reporte(errores=errores, cobertura=cobertura)
