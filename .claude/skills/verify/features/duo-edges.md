# Duo client / owner scenarios

Offline in-process harness (`scripts/verify_duo.py`). Stub LLM; real webhook, OrderStore, admin, stock sync.

```bash
PYTHONPATH=. .venv/bin/python scripts/verify_duo.py --scenario solo
PYTHONPATH=. .venv/bin/python scripts/verify_duo.py --scenario edges
.venv/bin/pytest wabot/tests/test_verify_duo_scenarios.py -q
```

## solo

Seed borrador → client YES → pendiente + owner notice → `aprobar N` → client notified; audio text-only; duplicate message id ignored.

## edges

YES pattern variants including `si, confirmar`; double YES; client NO cancel; typed reject + notify; reject tap → sinmotivo; free-text motivo + rechazo_no; second aprobar idempotent; forged client aprobar button ignored; concurrent two-owner race (**exact** `wins==1` and `dones==1`, no soft-pass); bad stock (qty > units) still approves with owner note; owner media; duplicate button message id.

Additional edges: concurrent double-YES (one owner notice, stays `pendiente`); owner aprobar+rechazar race (**exact** one win + one `ya resuelto`); empty / whitespace / garbage do not confirm; reentry after reject; multi-client independent approve; zero stock and invalid SKU still approve with faltante note.
