# Greeting and agent answer

## Sub-features
- Greeting reply listing what the bot can help with.
- Catalog answers from the tenant catalog through the RAG retriever and tools.

## How to get to it (user POV)
The customer sends "Hola" or asks about a Sistar garment on WhatsApp.

## Driving it with drive.py
Scenario `greeting`. Proof: outbox reply contains "precios".
Scenario `order_never_confirmed` exercises the agent loop. Proof: the reply never says the order is confirmed.

## Gotchas
`ctl.sh` exports `WABOT_AGENT=1` by default so the offline app runs the tool loop; set `WABOT_AGENT=0` to drive the legacy path.
