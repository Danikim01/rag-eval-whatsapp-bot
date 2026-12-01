#!/usr/bin/env python3
"""Offline client/owner harness for wabot (Sistar).

In-process TestClient + capture senders. No Meta, no Ollama for --scenario.
Seed drafts via OrderStore; YES/NO use real business.bot.reply.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from business.agent.provider import AssistantMessage
from business.bot import YES_PATTERN, reply as reply_completo
from business.catalogo.fuente import Variante
from business.catalogo.memoria import CatalogoMemoria
from business.respuesta import Respuesta
from business.triage import text_only_message
from wabot import app as app_module
from wabot.config import Settings
from wabot.orders import OrderStore, PedidoItem
from wabot.stock import StockSync
from wabot.store import MessageStore
from wabot.tests.test_app import FakeClock, NOW
from wabot.tests.test_notifier import FakeSender

SECRET = "verify-duo-secret"
OWNER = "5491125255035"
OWNER2 = "5491100000099"
CLIENT = "5491100000077"
CLIENTS = (CLIENT, "5491100000078", "5491100000079")
SCENARIOS = ("solo", "edges")
PHONE_ID = "PNID-verify-duo"


class StubProvider:
    def chat(self, messages, tools):
        return AssistantMessage(text="(stub verify_duo)")


class FakeRetriever:
    def retrieve(self, question, k=4):
        return []


class Duo:
    def __init__(
        self,
        data_dir: Path,
        *,
        stock_units: int | None = None,
        admins: frozenset[str] | None = None,
    ) -> None:
        self.data_dir = data_dir
        db = str(data_dir / "wabot.db")
        self.clock = FakeClock(NOW)
        self.sent: list[tuple[str, str]] = []
        self.owner_sender = FakeSender()
        self.orders = OrderStore(db)
        self.store = MessageStore(db)
        self.admins = admins or frozenset({OWNER})
        self._index = 0
        self._lock = threading.Lock()
        self.transcript: list[dict[str, str]] = []
        self.fuente: CatalogoMemoria | None = None
        stock: StockSync | None = None
        if stock_units is not None:
            self.fuente = CatalogoMemoria(
                [
                    Variante(
                        modelo="Remera",
                        color="Negro",
                        talle="M",
                        unidades=stock_units,
                        precio=1000,
                        categoria="Remeras",
                        descripcion="x",
                    )
                ]
            )
            stock = StockSync(self.fuente, self.orders, True)
        settings = Settings(
            "verify-duo",
            SECRET,
            "tok",
            PHONE_ID,
            "v0.0",
            db,
            OWNER,
            self.admins,
            "verify-duo-hmac",
        )

        def responder(question: str, history: list[tuple[str, str]], conversation_id: str) -> Respuesta:
            return reply_completo(
                question,
                history,
                OWNER,
                FakeRetriever(),
                lambda _prompt: "(stub generate)",
                provider=StubProvider(),
                catalogo=CatalogoMemoria([]),
                conversation_id=conversation_id,
                orders=self.orders,
            )

        async def sender(to: str, text: str) -> None:
            self.sent.append((to.lstrip("+"), text))

        kwargs: dict[str, Any] = {
            "settings": settings,
            "sender": sender,
            "store": self.store,
            "responder": responder,
            "owner_sender": self.owner_sender,
            "orders": self.orders,
            "clock": self.clock,
            "retry_delays": (),
            "sweep_interval": 3600.0,
        }
        if stock is not None:
            kwargs["stock"] = stock
        self.app = app_module.create_app(**kwargs)
        self.client = TestClient(self.app)

    def __enter__(self) -> Duo:
        self.client.__enter__()
        return self

    def __exit__(self, *args: object) -> None:
        self.client.__exit__(*args)

    def _next_id(self, prefix: str) -> str:
        with self._lock:
            self._index += 1
            return f"wamid.duo.{prefix}.{self._index}.{time.time_ns()}"

    def _post(self, body: dict) -> int:
        raw = json.dumps(body).encode()
        sig = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        resp = self.client.post(
            "/webhook",
            content=raw,
            headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"},
        )
        return resp.status_code

    def _payload(self, *messages: dict) -> dict:
        return {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WABA",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": PHONE_ID},
                                "messages": list(messages),
                            },
                        }
                    ],
                }
            ],
        }

    def _clear_rate_limit(self) -> None:
        self.clock.now += app_module.RATE_LIMIT_WINDOW_SECONDS + 1

    def client_text(self, text: str, phone: str = CLIENT, message_id: str | None = None) -> list[tuple[str, str]]:
        self._clear_rate_limit()
        before = len(self.sent)
        mid = message_id or self._next_id("c")
        msg = {
            "from": phone,
            "id": mid,
            "type": "text",
            "timestamp": str(int(self.clock.now)),
            "text": {"body": text},
        }
        status = self._post(self._payload(msg))
        rows = self.sent[before:]
        self.transcript.append({"who": f"client:{phone}", "text": text, "status": str(status), "out": repr(rows)})
        return rows

    def owner_text(self, text: str, phone: str = OWNER, message_id: str | None = None) -> list[tuple[str, str]]:
        before_sent = len(self.sent)
        mid = message_id or self._next_id("o")
        msg = {
            "from": phone,
            "id": mid,
            "type": "text",
            "timestamp": str(int(self.clock.now)),
            "text": {"body": text},
        }
        status = self._post(self._payload(msg))
        rows = self.sent[before_sent:]
        self.transcript.append({"who": f"owner:{phone}", "text": text, "status": str(status), "out": repr(rows)})
        return rows

    def owner_button(self, button_id: str, phone: str = OWNER, message_id: str | None = None) -> list[tuple[str, str]]:
        before_sent = len(self.sent)
        mid = message_id or self._next_id("b")
        msg = {
            "from": phone,
            "id": mid,
            "type": "interactive",
            "timestamp": str(int(self.clock.now)),
            "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "x"}},
        }
        status = self._post(self._payload(msg))
        rows = self.sent[before_sent:]
        self.transcript.append({"who": f"owner-btn:{phone}", "text": button_id, "status": str(status), "out": repr(rows)})
        return rows

    def client_button(self, button_id: str, phone: str = CLIENT, message_id: str | None = None) -> list[tuple[str, str]]:
        before = len(self.sent)
        mid = message_id or self._next_id("cb")
        msg = {
            "from": phone,
            "id": mid,
            "type": "interactive",
            "timestamp": str(int(self.clock.now)),
            "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "x"}},
        }
        status = self._post(self._payload(msg))
        rows = self.sent[before:]
        self.transcript.append({"who": f"client-btn:{phone}", "text": button_id, "status": str(status), "out": repr(rows)})
        return rows

    def unsupported(self, kind: str = "audio", phone: str = CLIENT, message_id: str | None = None) -> list[tuple[str, str]]:
        before = len(self.sent)
        mid = message_id or self._next_id(kind)
        msg = {
            "from": phone,
            "id": mid,
            "type": kind,
            "timestamp": str(int(self.clock.now)),
            kind: {"id": "MEDIA.x", "mime_type": "audio/ogg"},
        }
        status = self._post(self._payload(msg))
        rows = self.sent[before:]
        self.transcript.append({"who": f"media:{phone}", "text": kind, "status": str(status), "out": repr(rows)})
        return rows

    def seed_draft(
        self,
        phone: str = CLIENT,
        *,
        modelo: str = "Remera",
        color: str = "Negro",
        talle: str = "M",
        cantidad: int = 6,
        precio: int = 1000,
    ) -> int:
        total = cantidad * precio
        pedido = self.orders.crear_borrador(
            phone,
            [PedidoItem(modelo=modelo, color=color, talle=talle, cantidad=cantidad, precio=precio)],
            total,
            ahora=self.clock.now,
        )
        return pedido.id

    def outbound_to(self, wa_id: str) -> list[str]:
        return [text for to, text in self.sent if to == wa_id.lstrip("+")]

    def owner_notices(self) -> list[tuple]:
        return list(self.owner_sender.calls)


def check(checks: list[dict[str, Any]], name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail and not ok else ""))


def _any_text(rows: list[tuple[str, str]], *needles: str, to: str | None = None) -> bool:
    for dest, text in rows:
        if to is not None and dest != to:
            continue
        low = text.casefold()
        if all(n.casefold() in low for n in needles):
            return True
    return False


def run_scenario_solo() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="verify-duo-solo-") as tmp:
        with Duo(Path(tmp)) as duo:
            draft_id = duo.seed_draft()
            ok = duo.orders.get(draft_id).estado == "borrador"
            check(checks, "solo_seed_draft", ok, f"id={draft_id}")
            if not ok:
                problems.append("seed draft")

            rows = duo.client_text("sí")
            pedido = duo.orders.get(draft_id)
            ok = pedido is not None and pedido.estado == "pendiente"
            check(checks, "solo_yes_confirms", ok, pedido.estado if pedido else "missing")
            if not ok:
                problems.append(f"yes confirm: {pedido}")
            ok = _any_text(rows, "confirmado", to=CLIENT)
            check(checks, "solo_client_confirm_reply", ok, repr(rows))
            if not ok:
                problems.append(f"client confirm reply: {rows!r}")

            notices = duo.owner_notices()
            ok = any(c[1] == OWNER for c in notices)
            check(checks, "solo_owner_notified", ok, repr(notices))
            if not ok:
                problems.append(f"owner notice: {notices!r}")

            rows = duo.owner_text(f"aprobar {draft_id}")
            ok = duo.orders.get(draft_id).estado == "aprobado"
            check(checks, "solo_owner_approve", ok, duo.orders.get(draft_id).estado)
            if not ok:
                problems.append("owner approve state")
            ok = _any_text(rows, "aprobado", to=OWNER)
            check(checks, "solo_owner_approve_ack", ok, repr(rows))
            if not ok:
                problems.append(f"owner ack: {rows!r}")
            ok = any(c[1] == CLIENT for c in duo.owner_notices())
            check(checks, "solo_client_got_approval_notice", ok, repr(duo.owner_notices()))
            if not ok:
                problems.append("client approval notice")

            media = duo.unsupported("audio", CLIENT)
            notice = text_only_message(OWNER)
            ok = any(notice[:40] in text or ("solo" in text.casefold() and "texto" in text.casefold()) for _, text in media)
            check(checks, "solo_media_text_only", ok, repr(media))
            if not ok:
                problems.append(f"media: {media!r}")

            mid = duo._next_id("dedupe")
            duo.client_text("hola", message_id=mid)
            before = len(duo.sent)
            duo.client_text("hola", message_id=mid)
            ok = len(duo.sent) == before
            check(checks, "solo_dedupe_message_id", ok, f"sent_delta={len(duo.sent) - before}")
            if not ok:
                problems.append("dedupe")

            return {
                "mode": "solo",
                "checks": checks,
                "problems": problems,
                "transcript": duo.transcript,
                "pass": not problems and all(c["pass"] for c in checks),
            }


def run_scenario_edges() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    problems: list[str] = []
    notes = [
        "StubProvider + seeded drafts. Edges: YES variants, double confirm, cancel, "
        "owner reject paths, idempotent approve, forged button, concurrent owners, "
        "bad stock, media owner, duplicate button id, race double-YES, approve+reject race, "
        "empty/whitespace/garbage, zero stock, invalid SKU, reentry after reject, multi-client."
    ]

    yes_samples = ["sí", "si, confirmar", "Sí, confirmar!", "dale, confirmar", "si confirmado", "ok"]
    for sample in yes_samples:
        ok = YES_PATTERN.match(sample) is not None
        check(checks, f"edge_yes_pattern:{sample}", ok)
        if not ok:
            problems.append(f"YES_PATTERN miss: {sample!r}")

    with tempfile.TemporaryDirectory(prefix="verify-duo-edges-") as tmp:
        with Duo(Path(tmp), admins=frozenset({OWNER, OWNER2})) as duo:
            d1 = duo.seed_draft(CLIENT)
            rows = duo.client_text("si, confirmar", CLIENT)
            ok = duo.orders.get(d1).estado == "pendiente"
            check(checks, "edge_yes_si_confirmar_webhook", ok, duo.orders.get(d1).estado)
            if not ok:
                problems.append(f"si confirmar webhook: {rows!r}")

            rows = duo.client_text("sí", CLIENT)
            ok = duo.orders.get(d1).estado == "pendiente"
            check(checks, "edge_double_yes_stays_pendiente", ok)
            joined = "\n".join(t for _, t in rows)
            ok = "aprobaci" in joined.casefold() or "stub" in joined.casefold() or "pedido" in joined.casefold()
            check(checks, "edge_double_yes_reply", ok, joined)
            if not ok:
                problems.append(f"double yes reply: {joined!r}")

            d_cancel = duo.seed_draft(CLIENTS[1])
            duo.client_text("no", CLIENTS[1])
            ok = duo.orders.get(d_cancel).estado == "cancelado"
            check(checks, "edge_client_no_cancels", ok, duo.orders.get(d_cancel).estado)
            if not ok:
                problems.append("client no cancel")

            d2 = duo.seed_draft(CLIENT)
            duo.client_text("dale", CLIENT)
            rows = duo.owner_text(f"rechazar {d2} sin talle M")
            ok = duo.orders.get(d2).estado == "rechazado"
            check(checks, "edge_owner_reject_typed", ok, duo.orders.get(d2).estado)
            if not ok:
                problems.append(f"typed reject: {rows!r}")
            ok = any(c[1] == CLIENT and "sin talle" in str(c).casefold() for c in duo.owner_notices())
            check(checks, "edge_owner_reject_notifies_client", ok)
            if not ok:
                problems.append("reject notify client")

            d3 = duo.seed_draft(CLIENTS[2])
            duo.client_text("ok", CLIENTS[2])
            duo.owner_button(f"rechazar:{d3}")
            ok = duo.orders.get(d3).estado == "pendiente"
            check(checks, "edge_reject_tap_waits", ok)
            duo.owner_button(f"sinmotivo:{d3}")
            ok = duo.orders.get(d3).estado == "rechazado"
            check(checks, "edge_reject_sinmotivo", ok, duo.orders.get(d3).estado)
            if not ok:
                problems.append("sinmotivo")

            d4 = duo.seed_draft(CLIENT)
            duo.client_text("confirmo", CLIENT)
            duo.owner_text("no hay stock negro")
            ok = duo.orders.get(d4).estado == "pendiente"
            check(checks, "edge_freetext_asks_confirm", ok)
            duo.owner_button(f"rechazo_no:{d4}")
            ok = duo.orders.get(d4).estado == "pendiente"
            check(checks, "edge_rechazo_no_keeps_pending", ok, duo.orders.get(d4).estado)
            if not ok:
                problems.append("rechazo_no")

            d5 = duo.seed_draft(CLIENTS[1])
            duo.client_text("sí", CLIENTS[1])
            duo.owner_text(f"aprobar {d5}")
            before = len(duo.owner_sender.calls)
            rows = duo.owner_text(f"aprobar {d5}")
            ok = duo.orders.get(d5).estado == "aprobado"
            check(checks, "edge_second_approve_state", ok)
            ok = _any_text(rows, "ya resuelto", to=OWNER) or _any_text(rows, "resuelto", to=OWNER)
            check(checks, "edge_second_approve_ack", ok, repr(rows))
            if not ok:
                problems.append(f"second approve: {rows!r}")
            new_client = [c for c in duo.owner_sender.calls[before:] if len(c) > 1 and c[1] == CLIENTS[1]]
            ok = new_client == []
            check(checks, "edge_second_approve_no_client_spam", ok, repr(new_client))
            if not ok:
                problems.append(f"second approve spam: {new_client!r}")

            d6 = duo.seed_draft(CLIENT)
            duo.client_text("listo", CLIENT)
            before_estado = duo.orders.get(d6).estado
            duo.client_button(f"aprobar:{d6}")
            ok = duo.orders.get(d6).estado == before_estado == "pendiente"
            check(checks, "edge_forged_client_button", ok, duo.orders.get(d6).estado)
            if not ok:
                problems.append("forged button")

            media_o = duo.unsupported("image", OWNER)
            ok = any("solo" in t.casefold() and "texto" in t.casefold() for _, t in media_o)
            check(checks, "edge_media_owner", ok, repr(media_o))
            if not ok:
                problems.append(f"media owner: {media_o!r}")

            d8 = duo.seed_draft(CLIENT)
            duo.client_text("okey", CLIENT)
            mid = duo._next_id("dupbtn")
            duo.owner_button(f"aprobar:{d8}", message_id=mid)
            before_calls = len(duo.owner_sender.calls)
            before_sent = len(duo.sent)
            duo.owner_button(f"aprobar:{d8}", message_id=mid)
            ok = len(duo.sent) == before_sent and len(duo.owner_sender.calls) == before_calls
            check(checks, "edge_dup_button_id", ok)
            if not ok:
                problems.append("dup button id")
            ok = duo.orders.get(d8).estado == "aprobado"
            check(checks, "edge_dup_button_approved_once", ok, duo.orders.get(d8).estado)

            d9 = duo.seed_draft(CLIENTS[1])
            duo.client_text("sí", CLIENTS[1])

            before_out = {wa: len(duo.outbound_to(wa)) for wa in (OWNER, OWNER2)}

            def approve_as(phone: str) -> None:
                duo.owner_text(f"aprobar {d9}", phone=phone)

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(approve_as, OWNER)
                f2 = pool.submit(approve_as, OWNER2)
                f1.result()
                f2.result()
            replies = [
                "\n".join(duo.outbound_to(OWNER)[before_out[OWNER]:]),
                "\n".join(duo.outbound_to(OWNER2)[before_out[OWNER2]:]),
            ]
            wins = sum(
                1
                for t in replies
                if "aprobado" in t.casefold() and "ya resuelto" not in t.casefold()
            )
            dones = sum(1 for t in replies if "ya resuelto" in t.casefold())
            estado = duo.orders.get(d9).estado
            ok = estado == "aprobado" and wins == 1 and dones == 1
            check(
                checks,
                "edge_concurrent_owners_approve",
                ok,
                f"wins={wins} dones={dones} estado={estado} replies={replies!r}",
            )
            if not ok:
                problems.append(f"concurrent owners: wins={wins} dones={dones} replies={replies!r}")
            concurrent = {"wins": wins, "dones": dones, "estado": estado, "replies": replies}

            # Race: two concurrent YES from the same client
            d_race = duo.seed_draft(CLIENT)
            notices_before = len([c for c in duo.owner_notices() if len(c) > 1 and c[1] == OWNER])

            def yes_race() -> None:
                duo.client_text("sí", CLIENT)

            with ThreadPoolExecutor(max_workers=2) as pool:
                fy1 = pool.submit(yes_race)
                fy2 = pool.submit(yes_race)
                fy1.result()
                fy2.result()
            race_estado = duo.orders.get(d_race).estado
            notices_after = [c for c in duo.owner_notices() if len(c) > 1 and c[1] == OWNER]
            ok = race_estado == "pendiente"
            check(checks, "edge_race_double_yes_pendiente", ok, race_estado)
            if not ok:
                problems.append(f"race double yes estado: {race_estado}")
            ok = len(notices_after) == notices_before + 1
            check(
                checks,
                "edge_race_double_yes_one_owner_notice",
                ok,
                f"before={notices_before} after={len(notices_after)}",
            )
            if not ok:
                problems.append(
                    f"race double yes notices: before={notices_before} after={len(notices_after)}"
                )
            race_double_yes = {
                "estado": race_estado,
                "owner_notices_delta": len(notices_after) - notices_before,
            }

            # Race: owner aprobar + rechazar nearly concurrent
            d_ar = duo.seed_draft(CLIENTS[2])
            duo.client_text("sí", CLIENTS[2])
            before_ar = {wa: len(duo.outbound_to(wa)) for wa in (OWNER, OWNER2)}

            def approve_reject(phone: str, text: str) -> None:
                duo.owner_text(text, phone=phone)

            with ThreadPoolExecutor(max_workers=2) as pool:
                fa = pool.submit(approve_reject, OWNER, f"aprobar {d_ar}")
                fr = pool.submit(approve_reject, OWNER2, f"rechazar {d_ar} sin stock")
                fa.result()
                fr.result()
            ar_replies = [
                "\n".join(duo.outbound_to(OWNER)[before_ar[OWNER] :]),
                "\n".join(duo.outbound_to(OWNER2)[before_ar[OWNER2] :]),
            ]
            ar_estado = duo.orders.get(d_ar).estado
            ar_wins = sum(
                1
                for t in ar_replies
                if ("aprobado" in t.casefold() or "rechazado" in t.casefold())
                and "ya resuelto" not in t.casefold()
            )
            ar_dones = sum(1 for t in ar_replies if "ya resuelto" in t.casefold())
            ok = ar_estado in ("aprobado", "rechazado") and ar_wins == 1 and ar_dones == 1
            check(
                checks,
                "edge_concurrent_approve_reject",
                ok,
                f"wins={ar_wins} dones={ar_dones} estado={ar_estado} replies={ar_replies!r}",
            )
            if not ok:
                problems.append(
                    f"approve+reject race: wins={ar_wins} dones={ar_dones} "
                    f"estado={ar_estado} replies={ar_replies!r}"
                )
            concurrent_approve_reject = {
                "wins": ar_wins,
                "dones": ar_dones,
                "estado": ar_estado,
                "replies": ar_replies,
            }

            # Empty / whitespace / garbage must not confirm a draft
            d_noise = duo.seed_draft(CLIENT)
            empty_rows = duo.client_text("", CLIENT)
            ok = duo.orders.get(d_noise).estado == "borrador" and empty_rows == []
            check(checks, "edge_empty_message_ignored", ok, duo.orders.get(d_noise).estado)
            if not ok:
                problems.append(f"empty message: rows={empty_rows!r}")

            ws_rows = duo.client_text("   ", CLIENT)
            ok = duo.orders.get(d_noise).estado == "borrador"
            check(checks, "edge_whitespace_no_confirm", ok, duo.orders.get(d_noise).estado)
            if not ok:
                problems.append(f"whitespace confirm: {ws_rows!r}")

            junk_rows = duo.client_text("@@@###xyz", CLIENT)
            ok = duo.orders.get(d_noise).estado == "borrador"
            check(checks, "edge_garbage_no_confirm", ok, duo.orders.get(d_noise).estado)
            if not ok:
                problems.append(f"garbage confirm: {junk_rows!r}")

            # Reentry after reject: new draft can be confirmed and approved
            d_rej = duo.seed_draft(CLIENT)
            duo.client_text("sí", CLIENT)
            duo.owner_text(f"rechazar {d_rej} fuera de temporada")
            ok = duo.orders.get(d_rej).estado == "rechazado"
            check(checks, "edge_reentry_reject_first", ok, duo.orders.get(d_rej).estado)
            if not ok:
                problems.append("reentry reject")
            d_new = duo.seed_draft(CLIENT)
            duo.client_text("sí", CLIENT)
            ok = duo.orders.get(d_new).estado == "pendiente"
            check(checks, "edge_reentry_new_pendiente", ok, duo.orders.get(d_new).estado)
            if not ok:
                problems.append("reentry new pendiente")
            duo.owner_text(f"aprobar {d_new}")
            ok = (
                duo.orders.get(d_new).estado == "aprobado"
                and duo.orders.get(d_rej).estado == "rechazado"
            )
            check(
                checks,
                "edge_reentry_after_reject",
                ok,
                f"new={duo.orders.get(d_new).estado} old={duo.orders.get(d_rej).estado}",
            )
            if not ok:
                problems.append("reentry after reject approve")

            # Multi-client: independent drafts without Meta
            multi_ids = []
            for phone in (CLIENT, CLIENTS[1]):
                mid = duo.seed_draft(phone)
                duo.client_text("sí", phone)
                multi_ids.append((phone, mid))
            for phone, mid in multi_ids:
                ok = duo.orders.get(mid).estado == "pendiente"
                check(checks, f"edge_multi_client_pendiente:{phone}", ok, duo.orders.get(mid).estado)
                if not ok:
                    problems.append(f"multi pendiente {phone}")
            for phone, mid in multi_ids:
                duo.owner_text(f"aprobar {mid}")
            multi_states = {mid: duo.orders.get(mid).estado for _, mid in multi_ids}
            ok = all(estado == "aprobado" for estado in multi_states.values())
            check(checks, "edge_multi_client_both_approved", ok, repr(multi_states))
            if not ok:
                problems.append(f"multi approve: {multi_states!r}")

            transcript = list(duo.transcript)

    # Bad stock in a fresh Duo: qty 6 vs units 2 → approve + "a mano" note
    with tempfile.TemporaryDirectory(prefix="verify-duo-stock-") as tmp:
        with Duo(Path(tmp), stock_units=2) as stock_duo:
            d7 = stock_duo.seed_draft(CLIENT, cantidad=6)
            stock_duo.client_text("sí", CLIENT)
            rows = stock_duo.owner_text(f"aprobar {d7}")
            ok = stock_duo.orders.get(d7).estado == "aprobado"
            check(checks, "edge_bad_stock_still_approves", ok, stock_duo.orders.get(d7).estado)
            if not ok:
                problems.append("bad stock approve state")
            joined = "\n".join(t for _, t in rows)
            ok = "a mano" in joined.casefold() or "salvo" in joined.casefold()
            check(checks, "edge_bad_stock_owner_note", ok, joined)
            if not ok:
                problems.append(f"bad stock note: {joined!r}")
            transcript.extend(stock_duo.transcript)

    # Zero stock units → still approves with faltante note
    with tempfile.TemporaryDirectory(prefix="verify-duo-zero-stock-") as tmp:
        with Duo(Path(tmp), stock_units=0) as zero_duo:
            d_zero = zero_duo.seed_draft(CLIENT, cantidad=6)
            zero_duo.client_text("sí", CLIENT)
            rows = zero_duo.owner_text(f"aprobar {d_zero}")
            ok = zero_duo.orders.get(d_zero).estado == "aprobado"
            check(checks, "edge_zero_stock_still_approves", ok, zero_duo.orders.get(d_zero).estado)
            if not ok:
                problems.append("zero stock approve")
            joined = "\n".join(t for _, t in rows)
            ok = "a mano" in joined.casefold() or "salvo" in joined.casefold()
            check(checks, "edge_zero_stock_owner_note", ok, joined)
            if not ok:
                problems.append(f"zero stock note: {joined!r}")
            transcript.extend(zero_duo.transcript)

    # Invalid SKU (not in catalog) → approve + faltante note
    with tempfile.TemporaryDirectory(prefix="verify-duo-sku-") as tmp:
        with Duo(Path(tmp), stock_units=10) as sku_duo:
            d_sku = sku_duo.seed_draft(
                CLIENT, modelo="NoExiste", color="Rojo", talle="XL", cantidad=1
            )
            sku_duo.client_text("sí", CLIENT)
            rows = sku_duo.owner_text(f"aprobar {d_sku}")
            ok = sku_duo.orders.get(d_sku).estado == "aprobado"
            check(checks, "edge_invalid_sku_still_approves", ok, sku_duo.orders.get(d_sku).estado)
            if not ok:
                problems.append("invalid sku approve")
            joined = "\n".join(t for _, t in rows)
            ok = "noexiste" in joined.casefold() and (
                "a mano" in joined.casefold() or "salvo" in joined.casefold()
            )
            check(checks, "edge_invalid_sku_owner_note", ok, joined)
            if not ok:
                problems.append(f"invalid sku note: {joined!r}")
            transcript.extend(sku_duo.transcript)

    return {
        "mode": "edges",
        "checks": checks,
        "problems": problems,
        "skipped": [],
        "notes": notes,
        "transcript": transcript,
        "concurrent_owners": concurrent,
        "race_double_yes": race_double_yes,
        "concurrent_approve_reject": concurrent_approve_reject,
        "pass": not problems and all(c["pass"] for c in checks),
    }


def run_scenario(name: str = "solo") -> dict[str, Any]:
    if name == "solo":
        return run_scenario_solo()
    if name == "edges":
        return run_scenario_edges()
    raise ValueError(f"unknown scenario: {name!r}; expected one of {SCENARIOS}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline client/owner verify harness for wabot")
    parser.add_argument("--scenario", choices=SCENARIOS, help="asserted suite: solo or edges")
    parser.add_argument("--smoke", action="store_true", help="alias of --scenario solo")
    parser.add_argument("--out", type=Path, help="write JSON result")
    args = parser.parse_args(argv)
    if not args.scenario and not args.smoke:
        parser.error("pass --scenario solo|edges or --smoke")
    name = "solo" if args.smoke else args.scenario
    assert name is not None
    result = run_scenario(name)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    sys.exit(main())
