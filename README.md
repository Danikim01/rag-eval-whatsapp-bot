# rag-eval-whatsapp-bot

A retrieval-augmented generation (RAG) pipeline for a small wholesale shop, with an eval harness that scores every change, served as a WhatsApp Cloud API webhook.

The shop in the corpus ("Sistar"), its price lists, its sales conditions, and the owner chat are fictional.
The bot is being prepared for production at the business Sistar, so the corpus will move to real data.
Business data stays out of this repository.
Git ignores `docs/privacidad.md`, so they exist only on the machine that runs the bot.
The eval questions, the eval results, and the tests are public.

## What is in it

- `business/` holds the tenant-agnostic engine (agent, retriever, triage); `tenants/<id>/` holds each business config and its gitignored data. Select one with `TENANT`. It holds the agent, the catalog-backed RAG retriever, and the triage step.
- `wabot/` holds the FastAPI webhook that receives WhatsApp messages and replies with the pipeline.
  It stores each message in SQLite before it acknowledges Meta, so a crash does not lose a message.
- `Dockerfile`, `docker-compose.yml`, and `Caddyfile` run the webhook behind automatic HTTPS.
- `groundtruth/` holds a 2nd golden set, built from the FastAPI documentation, with a validator.
- `.claude/skills/verify/` holds a script that drives a running offline instance of the webhook.

## Quickstart

You need Python 3.12 or later and [Ollama](https://ollama.com) running locally.

1. Pull the two default models.

	```
	ollama pull qwen3:8b
	ollama pull bge-m3
	```

2. Install the dependencies.

	```
	python -m venv .venv
	.venv/bin/pip install -e . pytest
	```

3. Run the tests. They need no network and no Ollama.

	```
	.venv/bin/python -m pytest -q
	```

	
## Run with Docker

The compose file starts the webhook and Caddy.
Caddy gets a TLS certificate for your domain and proxies only `/webhook` and `/health`.
Every other path returns 404.

1. Point a DNS record for your domain at the server.
2. Copy `wabot/.env.example` to `.env` in the repository root and fill in every value, including `DOMAIN`.
3. Start the stack.

	```
	docker compose up -d --build
	```

4. Check the webhook.

	```
	curl https://$DOMAIN/health
	```

	The response is `{"status": "ok"}`.

The SQLite database lives in the `wabot-data` volume, so it survives a rebuild.
The webhook needs a model provider.
By default it reaches Ollama on the host through `OLLAMA_URL`.
Ollama listens only on `127.0.0.1` by default, and a container cannot reach that address.
On a server, set `LLM_PROVIDER`, `LLM_MODEL`, `EMBED_PROVIDER`, and `EMBED_MODEL` to an API provider instead.
Run a single webhook process, because the per-sender locks and the retry queue live in memory.

## Documentation

- [Architecture](docs/architecture.md) explains why the pipeline has the parts it has.
- [Webhook](docs/webhook.md) lists the environment variables, the endpoints, the delivery guarantees, and the checks that run on each message.

## License

[MIT](LICENSE).
