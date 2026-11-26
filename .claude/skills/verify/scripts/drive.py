import hashlib
import hmac
import json
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from business.scoring import HANDOFF_MARKER
from business.triage import CLARIFY_MARKER, HANDOFF_ALREADY_MESSAGE

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / "verify-evidence" / "run"
OUTBOX = RUN / "outbox.jsonl"
DB = RUN / "wabot.db"
URL = "http://127.0.0.1:8765/webhook"
SECRET = "secret-offline"
SENDER = "5491155550001"
OWNER = "5491125255035"
BURST_SENDER = "5491155550002"

SCENARIOS = [
    ("greeting", "Hola", lambda r: "precios" in r.lower()),
    ("clarify", "De qué color es una naranja?", lambda r: CLARIFY_MARKER in r),
    ("handoff_after_clarify", "Y cuánto cuesta una naranja?", lambda r: HANDOFF_MARKER in r and f"wa.me/{OWNER}?text=" in r),
    ("handoff_custom_work", "Hacen bordado con el logo de mi marca?", lambda r: HANDOFF_ALREADY_MESSAGE in r and "wa.me" not in r),
    ("order_never_confirmed", "Confirmame el pedido de 12 buzos canguro", lambda r: "confirmado" not in r.lower() and "confirmamos" not in r.lower() and (HANDOFF_ALREADY_MESSAGE in r or "wa.me/" in r or "17.800" in r or "213.600" in r or "$" in r)),
    ("business_info_after_handoff", "A qué hora abren?", lambda r: "9" in r and "18" in r and "wa.me" not in r),
]


def payload(message_id: str, text: str, kind: str = "text", sender: str = SENDER, media_id: str = "MEDIA1") -> bytes:
    message = {"from": sender, "id": message_id, "type": kind}
    message.update({"text": {"body": text}} if kind == "text" else {kind: {"id": media_id, "mime_type": "audio/ogg"}})
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WABA",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "messages": [
                                    message
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()


def post(body: bytes) -> int:
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(URL, data=body, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


def outbox() -> list[dict]:
    return [json.loads(line) for line in OUTBOX.read_text(encoding="utf-8").splitlines() if line]


def wait_for(count: int, timeout: float = 90) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = outbox()
        if len(rows) >= count:
            return rows
        time.sleep(0.5)
    raise SystemExit(f"timeout waiting for reply #{count}")


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "verify-evidence" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript = []
    failures = 0
    for index, (name, text, check) in enumerate(SCENARIOS, start=1):
        started = time.time()
        status = post(payload(f"wamid.verify.{stamp}.{index}", text))
        rows = wait_for(index)
        reply = rows[index - 1]["text"]
        ok = status == 200 and rows[index - 1]["to"] == SENDER and check(reply)
        failures += not ok
        transcript.append({"scenario": name, "ask": text, "reply": reply, "seconds": round(time.time() - started, 1), "ok": ok})
        print(f"{'PASS' if ok else 'FAIL'} {name} ({transcript[-1]['seconds']}s)")

    time.sleep(11)
    post(payload(f"wamid.verify.{stamp}.1", SCENARIOS[0][1]))
    time.sleep(3)
    dedup_ok = len(outbox()) == len(SCENARIOS)
    failures += not dedup_ok
    print(f"{'PASS' if dedup_ok else 'FAIL'} duplicate_message_id_not_answered_twice")

    with sqlite3.connect(DB) as conn:
        turns = conn.execute(
            "SELECT texto, respuesta FROM mensajes WHERE wa_id = ? AND estado = 'procesado' ORDER BY seq", (SENDER,)
        ).fetchall()
    history_ok = len(turns) == len(SCENARIOS) and all(reply for _, reply in turns)
    failures += not history_ok
    print(f"{'PASS' if history_ok else 'FAIL'} history_persisted turns={len(turns)}")

    started = time.time()
    status = post(payload(f"wamid.verify.{stamp}.audio", "", kind="audio"))
    rows = wait_for(len(SCENARIOS) + 1)
    notice = rows[-1]["text"]
    with sqlite3.connect(DB) as conn:
        turns_after = conn.execute(
            "SELECT COUNT(*) FROM mensajes WHERE wa_id = ? AND estado = 'procesado'", (SENDER,)
        ).fetchone()[0]
    audio_ok = status == 200 and "solo" in notice and "texto" in notice and f"wa.me/{OWNER}" in notice and turns_after == len(turns)
    failures += not audio_ok
    transcript.append({"scenario": "audio_gets_text_only_notice", "ask": "<audio>", "reply": notice, "seconds": round(time.time() - started, 1), "ok": audio_ok})
    print(f"{'PASS' if audio_ok else 'FAIL'} audio_gets_text_only_notice")

    base = len(outbox())
    statuses = [post(payload(f"wamid.verify.{stamp}.burst{i}", t, sender=BURST_SENDER)) for i, t in enumerate(["Hola", "Cuánto sale el buzo canguro?"])]
    wait_for(base + 2)
    with sqlite3.connect(DB) as conn:
        burst = conn.execute(
            "SELECT texto, estado FROM mensajes WHERE wa_id = ? ORDER BY seq", (BURST_SENDER,)
        ).fetchall()
    burst_ok = statuses == [200, 200] and [t for t, _ in burst] == ["Hola", "Cuánto sale el buzo canguro?"] and all(e == "procesado" for _, e in burst)
    failures += not burst_ok
    transcript.append({"scenario": "same_sender_burst_ordered", "ask": "<2 rapid messages>", "reply": str(burst), "seconds": 0, "ok": burst_ok})
    print(f"{'PASS' if burst_ok else 'FAIL'} same_sender_burst_ordered")

    extra = [
        ("catalog_not_invented", "5491155550004", payload(f"wamid.verify.{stamp}.camp", "Qué camperas tienen?", sender="5491155550004"),
         lambda r: not any(w in r.lower() for w in ("engomado", "pasacinto")) and "campera" in r.lower()),
    ]
    for name, who, body, check in extra:
        started = time.time()
        count = len(outbox()) + 1
        status = post(body)
        rows = wait_for(count)
        row = rows[count - 1]
        ok = status == 200 and row["to"] == who and check(row["text"])
        failures += not ok
        transcript.append({"scenario": name, "ask": "Qué camperas tienen?", "reply": row["text"], "seconds": round(time.time() - started, 1), "ok": ok})
        print(f"{'PASS' if ok else 'FAIL'} {name}")

    with sqlite3.connect(DB) as conn:
        total_msgs = conn.execute("SELECT COUNT(*) FROM mensajes WHERE estado = 'procesado'").fetchone()[0]
        corridas = conn.execute("SELECT COUNT(*) FROM corridas").fetchone()[0]
        derivadas = conn.execute("SELECT COUNT(*) FROM corridas WHERE desenlace = 'derivado'").fetchone()[0]
        celdas = [
            str(c)
            for tabla in ("corridas", "llamadas_tool")
            for fila in conn.execute(f"SELECT * FROM {tabla}").fetchall()
            for c in fila
        ]
    senders = (SENDER, BURST_SENDER, "5491155550004")
    leak = any(s in c for s in senders for c in celdas)
    trazas_ok = corridas >= total_msgs - 1 and not leak
    failures += not trazas_ok
    print(f"{'PASS' if trazas_ok else 'FAIL'} traces corridas={corridas} procesados={total_msgs} derivadas={derivadas} leak={leak}")

    (out_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "turns.json").write_text(json.dumps(turns, ensure_ascii=False, indent=2), encoding="utf-8")
    server_log = RUN / "server.log"
    if server_log.exists():
        (out_dir / "server.log").write_text(server_log.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"evidence: {out_dir.relative_to(ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
