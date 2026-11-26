from pathlib import Path

from business.loader import Chunk

SOURCE = "negocio"


def cargar_negocio(path: Path) -> list[Chunk]:
    if not path.is_file():
        return []
    bloques = [b.strip() for b in path.read_text(encoding="utf-8").split("\n\n")]
    return [Chunk(id=f"negocio-{i}", text=b, source=SOURCE) for i, b in enumerate(b for b in bloques if b)]
