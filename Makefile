.PHONY: up migrate check run-api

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
