from typing import Protocol

from pydantic import BaseModel, Field

TTL_SEGUNDOS = 7200.0


class EstadoConversacion(BaseModel):
    modelo: str | None = None
    colores: list[str] = Field(default_factory=list)
    talles: list[str] = Field(default_factory=list)
    cantidad: int | None = None
    modo: str | None = None
    updated_at: float = 0.0

    def render(self, modelos_con_fotos: list[str] | None = None) -> str:
        lineas: list[str] = []
        if self.modelo:
            lineas.append(f"- Modelo en foco: {self.modelo}")
        if self.colores:
            lineas.append(f"- Colores: {', '.join(self.colores)}")
        if self.talles:
            lineas.append(f"- Talles: {', '.join(self.talles)}")
        if self.cantidad is not None:
            lineas.append(f"- Cantidad: {self.cantidad}")
        if self.modo:
            lineas.append(f"- Modo: {self.modo}")
        if not lineas:
            return ""
        if modelos_con_fotos:
            lineas.append(f"- Modelos con fotos ya enviadas: {', '.join(modelos_con_fotos)}")
        cabecera = (
            "Estado actual de la conversación (lo registra el sistema; "
            "usalo para no volver a preguntar lo que el cliente ya dijo):"
        )
        return "\n".join([cabecera, *lineas])


def _norm(texto: str) -> str:
    return " ".join(texto.lower().split())


def _sumar(actuales: list[str], nuevos: list[str]) -> list[str]:
    resultado = list(actuales)
    vistos = {_norm(x) for x in resultado}
    for item in nuevos:
        if item and _norm(item) not in vistos:
            resultado.append(item)
            vistos.add(_norm(item))
    return resultado


class EstadoCollector:
    def __init__(self) -> None:
        self._reportes: list[dict] = []

    def reportar(
        self,
        modelo: str | None = None,
        color: str | None = None,
        talle: str | None = None,
        colores: list[str] | None = None,
        talles: list[str] | None = None,
        cantidad: int | None = None,
        modo: str | None = None,
    ) -> None:
        if not modelo:
            return
        self._reportes.append(
            {
                "modelo": modelo,
                "colores": [*(colores or []), *([color] if color else [])],
                "talles": [*(talles or []), *([talle] if talle else [])],
                "cantidad": cantidad,
                "modo": modo,
            }
        )

    def aplicar(self, previo: EstadoConversacion | None) -> EstadoConversacion | None:
        if not self._reportes:
            return previo
        estado = previo.model_copy(deep=True) if previo else EstadoConversacion()
        for reporte in self._reportes:
            if estado.modelo is None or _norm(estado.modelo) != _norm(reporte["modelo"]):
                estado = EstadoConversacion(modelo=reporte["modelo"])
            estado.colores = _sumar(estado.colores, reporte["colores"])
            estado.talles = _sumar(estado.talles, reporte["talles"])
            if reporte["cantidad"] is not None:
                estado.cantidad = reporte["cantidad"]
            if reporte["modo"]:
                estado.modo = reporte["modo"]
        return estado


class EstadoStore(Protocol):
    def get(self, wa_id: str) -> EstadoConversacion | None: ...

    def save(self, wa_id: str, estado: EstadoConversacion) -> None: ...

    def clear(self, wa_id: str) -> None: ...
