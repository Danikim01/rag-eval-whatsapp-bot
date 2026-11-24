from pydantic import BaseModel, Field

from business.agent.tools import NullableStr, Tool
from business.catalogo.fuente import FuenteCatalogo
from business.catalogo.medidas import Ficha, MedidasSheet

SIN_DATO = (
    "No hay medidas ni detalles cargados para {modelo}. "
    "No inventes ningun dato: ofrece derivar la consulta a una persona del equipo."
)


class ConsultarMedidasArgs(BaseModel):
    modelo: str = Field(min_length=1, max_length=200, description="Nombre del modelo, por ejemplo 'pollera mini bengalina'")
    talle: NullableStr = Field(default=None, max_length=20, description="Talle consultado, por ejemplo 'T2'. Omitilo para ver todos los talles")


def _medidas_txt(medidas: dict[str, float]) -> str:
    return ", ".join(f"{nombre} {cm:g} cm" for nombre, cm in medidas.items())


def _detalle_txt(ficha: Ficha) -> list[str]:
    lineas = []
    if ficha.tela:
        lineas.append(f"Tela: {ficha.tela}")
    if ficha.detalles:
        lineas.append(f"Detalles: {ficha.detalles}")
    return lineas


def build_consultar_medidas(fuente: FuenteCatalogo, hoja: MedidasSheet) -> Tool:
    def consultar_medidas(args: ConsultarMedidasArgs) -> str:
        """Devuelve medidas en cm, tela y detalles de un modelo. Args: modelo (nombre), talle (opcional). Unica fuente valida para medidas y tela."""
        variantes = fuente.buscar_variantes(args.modelo)
        modelos = {v.modelo_id: v.modelo for v in variantes}
        if not modelos:
            return f"No encontre el modelo '{args.modelo}' en el catalogo."
        if len(modelos) > 1:
            return "Hay varios modelos posibles: " + ", ".join(sorted(modelos.values())) + ". Pedile al cliente que aclare cual."
        modelo_id, nombre = next(iter(modelos.items()))
        talles = [args.talle] if args.talle else hoja.talles_de(modelo_id)
        fichas = [(t, hoja.ficha(modelo_id, t)) for t in (talles or [""])]
        fichas = [(t, f) for t, f in fichas if f is not None]
        if not fichas:
            return SIN_DATO.format(modelo=nombre)
        lineas = [f"{nombre}:"]
        for talle, ficha in fichas:
            if talle:
                if ficha.medidas:
                    lineas.append(f"Talle {talle}: {_medidas_txt(ficha.medidas)}")
                else:
                    lineas.append(f"Talle {talle}: sin medidas cargadas, no inventes valores.")
        lineas.extend(_detalle_txt(fichas[0][1]))
        if len(lineas) == 1:
            return SIN_DATO.format(modelo=nombre)
        return "\n".join(lineas)

    return Tool("consultar_medidas", consultar_medidas.__doc__ or "", ConsultarMedidasArgs, consultar_medidas)
