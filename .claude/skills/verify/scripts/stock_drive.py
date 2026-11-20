import json
import re
import sys
import time
from datetime import datetime

import drive

def _asks(r: str, *words: str) -> bool:
    return "?" in r and all(re.search(w, r, re.I) for w in words)


def _no_verdict(r: str) -> bool:
    return not re.search(r"\bhay\b|tenemos(?! más de un)|hay stock", r, re.I)


UP = [
    ("hay_sin_derivar", "Tenés remera básica azul talle M? Necesito 10", lambda r: bool(re.search(r"\bhay\b|tenemos|s[ií]\b", r, re.I)) and "no hay" not in r.lower() and not re.search(r"persona|comercial|equipo|derivar", r, re.I) and not re.search(r"\b20\b", r)),
    ("sin_stock_para_cantidad", "Necesito 25 remeras básicas azul talle M, hay?", lambda r: "no hay" in r.lower() and not re.search(r"\b20\b", r)),
    ("falta_color", "Tenés jean recto talle 40? Quiero 3", lambda r: _asks(r, r"color", r"azul", r"negro") and _no_verdict(r)),
    ("falta_talle", "Tenés remera básica azul? Quiero 5", lambda r: _asks(r, r"talle", r"\bL\b", r"\bM\b") and _no_verdict(r)),
    ("falta_cantidad", "Tenés jean recto azul talle 40?", lambda r: _asks(r, r"cu[aá]nt|cantidad|unidades") and _no_verdict(r) and not re.search(r"\b14\b", r)),
    ("falta_todo", "Tenés remera básica?", lambda r: _asks(r, r"color", r"talle", r"cu[aá]nt|cantidad|unidades") and _no_verdict(r)),
    ("modelo_ambiguo_pregunta", "Tenés remera en negro? Quiero 3", lambda r: "?" in r and bool(re.search(r"b[aá]sica", r, re.I)) and "oversize" in r.lower() and not re.search(r"\b(30|5)\b", r)),
]
DOWN = [
    ("fuente_caida", "Tenés buzo canguro gris M? Quiero 5", lambda r: bool(re.search(r"no (puedo|pude|se puede)|ahora|momento", r, re.I)) and "hay stock" not in r.lower()),
]


def wait_reply(sender: str, timeout: float = 120) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for row in drive.outbox():
            if row["to"] == sender:
                return row["text"]
        time.sleep(0.5)
    raise SystemExit(f"timeout waiting for reply to {sender}")


def main() -> int:
    mode = sys.argv[1]
    scenarios = UP if mode == "up" else DOWN
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = drive.ROOT / "verify-evidence" / f"stock-{mode}-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript, failures = [], 0
    for index, (name, text, check) in enumerate(scenarios, start=1):
        drive.SENDER = f"54911555500{index:02d}"
        started = time.time()
        status = drive.post(drive.payload(f"wamid.stock.{stamp}.{index}", text))
        reply = wait_reply(drive.SENDER)
        ok = status == 200 and check(reply)
        failures += not ok
        transcript.append({"scenario": name, "ask": text, "reply": reply, "seconds": round(time.time() - started, 1), "ok": ok})
        print(f"{'PASS' if ok else 'FAIL'} {name} ({transcript[-1]['seconds']}s)\n  > {text}\n  < {reply}")
    (out_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"evidence: {out_dir.relative_to(drive.ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
