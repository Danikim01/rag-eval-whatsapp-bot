import asyncio
import json
import re
import sys
import time
from datetime import datetime

import drive

from wabot.media_fetch import fetch_image

SETTLE_SECONDS = 4

SCENARIOS = [
    ("un_color", "Mostrame fotos de la pollera tubo negra", 1, lambda t, c: True),
    ("dos_prendas", "Pasame fotos del blazer clásico sastrero negro y de la pollera secretaria beige", 2, lambda t, c: True),
    ("sin_color_foto_compartida", "Quiero ver fotos de la pollera tubo", 2, lambda t, c: "persona" not in t.lower()),
    ("todos_los_colores", "Mostrame fotos de la pollera tubo en todos los colores y del blazer en todos los colores", 3, lambda t, c: "persona" not in t.lower()),
    ("sin_pedido_de_fotos", "Cuánto sale el blazer clásico sastrero?", 0, lambda t, c: True),
]


def _found(reply: str) -> bool:
    return not re.search(r"no se encontr|no encontr|no tengo|no puedo|te paso con", reply, re.I)


def _with_images(minimum: int):
    return lambda new, reply: _found(reply) and sum(1 for r in new if "image" in r) >= minimum


BUG4 = [
    ("pollera_negra_engomado", ["Mandame foto de la pollera negra engomado"], [_with_images(1)]),
    ("pollera_mini_engomado_negro", ["Mandame fotos de la pollera mini engomado negro"], [_with_images(1)]),
    ("dos_colores_mismo_modelo", ["Mandame fotos de la pollera mini engomado en negro y en beige"], [_with_images(2)]),
    ("blazer_beige_tres_fotos", ["Mandame fotos del blazer clásico sastrero beige"], [_with_images(3)]),
    (
        "otra_foto_tras_la_primera",
        ["Mandame foto de la pollera mini engomado negro", "Mandame otra foto"],
        [_with_images(1), lambda new, reply: _found(reply)],
    ),
]


def run_bug4(stamp: str, out_dir) -> int:
    transcript, failures = [], 0
    for index, (name, turns, checks) in enumerate(BUG4, start=1):
        sender = f"54911{stamp.replace('-', '')[-6:]}{index:02d}"
        ok_all, log = True, []
        for turn, (text, check) in enumerate(zip(turns, checks), start=1):
            before = len([r for r in drive.outbox() if r["to"] == sender])
            rows = run_turn(sender, text, f"wamid.bug4.{stamp}.{index}.{turn}")
            new = rows[before:]
            reply = next((r["text"] for r in new if "text" in r), "")
            images = [r for r in new if "image" in r]
            ok = check(new, reply)
            ok_all = ok_all and ok
            log.append({"ask": text, "reply": reply, "images": [i["image"] for i in images], "ok": ok})
            print(f"{'PASS' if ok else 'FAIL'} {name} t{turn}\n  > {text}\n  < {reply}\n  [{len(images)} img]")
        failures += not ok_all
        transcript.append({"scenario": name, "turns": log, "ok": ok_all})
    (out_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"evidence: {out_dir.relative_to(drive.ROOT)}")
    return 1 if failures else 0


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
    mode = sys.argv[1] if len(sys.argv) > 1 else "legacy"
    out_dir = drive.ROOT / "verify-evidence" / f"fotos-{mode}-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    if mode == "bug4":
        return run_bug4(stamp, out_dir)
    transcript, failures = [], 0
    for index, (name, text, expected, _) in enumerate(SCENARIOS, start=1):
        started = time.time()
        rows = run_turn(f"54911555600{index:02d}", text, f"wamid.fotos.{stamp}.{index}")
        reply = next(r["text"] for r in rows if "text" in r)
        images = [r for r in rows if "image" in r]
        if expected is None:
            ok = not images and "?" in reply and bool(re.search(r"color|negro|beige|marino", reply, re.I))
        else:
            ok = len(images) == expected
        downloads = []
        for image in images:
            got = asyncio.run(fetch_image(image["image"]))
            downloads.append({"url": image["image"], "bytes": len(got.data) if got else 0, "mime": got.mime if got else None})
            ok = ok and got is not None
        failures += not ok
        transcript.append({"scenario": name, "ask": text, "reply": reply, "images": images, "downloads": downloads, "seconds": round(time.time() - started, 1), "ok": ok})
        print(f"{'PASS' if ok else 'FAIL'} {name} ({transcript[-1]['seconds']}s)\n  > {text}\n  < {reply}")
        for image, dl in zip(images, downloads):
            print(f"  [img] {image['caption']!r} -> {dl['mime']} {dl['bytes']} bytes")
    (out_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"evidence: {out_dir.relative_to(drive.ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
