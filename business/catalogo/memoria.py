from business.catalogo.fuente import ItemStock, ResultadoStock, Variante


class CatalogoMemoria:
    def __init__(self, variantes: list[Variante]) -> None:
        self._variantes = list(variantes)

    def buscar_variantes(self, modelo: str, color: str | None = None, talle: str | None = None) -> list[Variante]:
        return [
            v
            for v in self._variantes
            if v.modelo.lower() == modelo.lower()
            and (color is None or v.color.lower() == color.lower())
            and (talle is None or v.talle.lower() == talle.lower())
        ]

    def listar_variantes(self, categoria: str | None = None) -> list[Variante]:
        return [v for v in self._variantes if categoria is None or v.categoria == categoria]

    def descontar_stock(self, items: list[ItemStock]) -> ResultadoStock:
        aplicados: list[ItemStock] = []
        faltantes: list[ItemStock] = []
        for item in items:
            indice = next(
                (
                    n
                    for n, v in enumerate(self._variantes)
                    if v.modelo.lower() == item.modelo.lower()
                    and v.color.lower() == item.color.lower()
                    and v.talle.lower() == item.talle.lower()
                ),
                None,
            )
            if indice is None or self._variantes[indice].unidades < item.cantidad:
                faltantes.append(item)
                continue
            actual = self._variantes[indice]
            self._variantes[indice] = actual.model_copy(update={"unidades": actual.unidades - item.cantidad})
            aplicados.append(item)
        return ResultadoStock(aplicados=aplicados, faltantes=faltantes)
