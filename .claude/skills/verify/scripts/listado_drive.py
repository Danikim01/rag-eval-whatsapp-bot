import json
import re
import sys
import time
from datetime import datetime

import drive

from business.agent.tools_listado import LISTADO_CLOSING
from business.tenant import load_tenant
from business.catalogo.sheet import normalizar, parse_csv

CSV_PATH = load_tenant().catalogo_csv
SETTLE_SECONDS = 4
VARIANTES = parse_csv(CSV_PATH.read_text(encoding="utf-8"))
MODELOS = {normalizar(v.modelo) for v in VARIANTES}
CATEGORIAS = {v.categoria for v in VARIANTES}


def _lineas_modelo(texto: str) -> list[str]:
    return [l for l in texto.splitlines() if re.search(r" - \$\d+ - ", l)]


def _sin_inventos(texto: str) -> bool:
    return all(normalizar(l.split(" - $")[0]) in MODELOS for l in _lineas_modelo(texto))


def _limpio(texto: str) -> bool:
    return "[RESPUESTA_AL_CLIENTE]" not in texto and not re.search(r"\bunidades\b|\btalles?\b", texto, re.I)


def _catalogo(texto: str, imgs: int) -> bool:
    return (
        imgs == 0
        and len(_lineas_modelo(texto)) == len(MODELOS)
        and all(c in texto for c in CATEGORIAS)
        and load_tenant().web_url in texto
        and texto.endswith(LISTADO_CLOSING)
        and _sin_inventos(texto)
    )


def _polleras(texto: str, imgs: int) -> bool:
    esperadas = {normalizar(v.modelo) for v in VARIANTES if normalizar(v.categoria).startswith("pollera")}
    lineas = _lineas_modelo(texto)
    return (
        imgs == 0
        and {normalizar(l.split(" - $")[0]) for l in lineas} == esperadas
        and load_tenant().web_url in texto
        and texto.endswith(LISTADO_CLOSING)
    )


def _zapatos(texto: str, imgs: int) -> bool:
    return imgs == 0 and "?" in texto and any(normalizar(c) in normalizar(texto) for c in CATEGORIAS) and not _lineas_modelo(texto)


def _todas_las_fotos(texto: str, imgs: int) -> bool:
    return imgs == 0 and bool(_lineas_modelo(texto)) and texto.endswith(LISTADO_CLOSING)


SCENARIOS = [
    ("catalogo_completo", "Mostrame el catálogo", _catalogo),
    ("una_categoria", "Qué polleras tienen?", _polleras),
    ("categoria_inexistente", "Tienen zapatos?", _zapatos),
    ("fotos_de_todas", "Mandame fotos de todas las polleras", _todas_las_fotos),
]


def run_turn(sender: str, text: str, message_id: str, timeout: float = 150) -> list[dict]:
    drive.SENDER = sender
    status = drive.post(drive.payload(message_id, text))
    if status != 200:
        raise SystemExit(f"webhook status {status}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if any(r["to"] == sender and "text" in r for r in drive.outbox()):
            time.sleep(SETTLE_SECONDS)
            return [r for r in drive.outbox() if r["to"] == sender]
        time.sleep(0.5)
    raise SystemExit(f"timeout waiting for reply to {sender}")


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = drive.ROOT / "verify-evidence" / f"listado-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript, failures = [], 0
    for index, (name, text, check) in enumerate(SCENARIOS, start=1):
        started = time.time()
        rows = run_turn(f"54911555700{index:02d}", text, f"wamid.listado.{stamp}.{index}")
        reply = next(r["text"] for r in rows if "text" in r)
        images = [r for r in rows if "image" in r]
        ok = check(reply, len(images)) and _limpio(reply)
        failures += not ok
        transcript.append({"scenario": name, "ask": text, "reply": reply, "images": len(images), "seconds": round(time.time() - started, 1), "ok": ok})
        print(f"{'PASS' if ok else 'FAIL'} {name} ({transcript[-1]['seconds']}s, {len(images)} img)\n  > {text}\n  < {reply}")
    (out_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"evidence: {out_dir.relative_to(drive.ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
