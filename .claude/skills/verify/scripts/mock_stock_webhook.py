import csv
import json
import os
import sys
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer

CSV_PATH = sys.argv[1]
PORT = int(sys.argv[2])
TOKEN = os.environ["STOCK_WEBHOOK_TOKEN"]


def norm(value: str) -> str:
    base = unicodedata.normalize("NFD", value)
    return "".join(c for c in base if unicodedata.category(c) != "Mn").strip().lower()


def apply(items: list[dict]) -> dict:
    with open(CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames
        rows = list(reader)
    aplicados, faltantes = [], []
    for item in items:
        row = next(
            (r for r in rows if norm(r["modelo"]) == norm(item["modelo"]) and norm(r["color"]) == norm(item["color"]) and norm(r["talle"]) == norm(item["talle"])),
            None,
        )
        if row is None or int(row["unidades"]) < item["cantidad"]:
            faltantes.append(item)
            continue
        row["unidades"] = str(int(row["unidades"]) - item["cantidad"])
        aplicados.append(item)
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return {"ok": True, "aplicados": aplicados, "faltantes": faltantes}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        out = {"ok": False, "error": "token"} if body.get("token") != TOKEN else apply(body.get("items", []))
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
