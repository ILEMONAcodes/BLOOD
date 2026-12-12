.PHONY: up migrate check run-api run-ingestor

up:
	docker compose up --wait --wait-timeout 60

migrate:
	uv run --locked alembic upgrade head

check:
	uv sync --locked
	uv run --no-sync ruff check .
	uv run --no-sync mypy mi tests
	uv run --no-sync pytest

run-api:
	uv run --locked uvicorn mi.api.main:app

run-ingestor:
	uv run --locked python -m mi.ingest

.PHONY: run-snapshots

run-snapshots:
	uv run --locked python -m mi.market

.PHONY: run-bot kill-buys

run-bot:
	uv run --locked python -m mi.bot

kill-buys:
	uv run --locked python -m mi.bot --kill

.PHONY: run-worker

run-worker:
	uv run --locked python -m mi.worker
