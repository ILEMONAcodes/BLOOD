import asyncio
import json
import os
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.bot.__main__ import run
from mi.bot.runner import poll
from mi.core.config import Settings
from mi.db.breaker import breaker_state
from mi.db.connection import database_url
from mi.db.models import BuyBreaker, TelegramCommand
from mi.providers.telegram import TelegramClient, TelegramError

_BOT_ID = 123456
_USER = 12345
_STRANGER = 23456
_TOKEN = "123456:fixture_token"


def _message(
    update_id: int, text: str, *, user: int = _USER, chat_type: str = "private",
) -> dict[str, object]:
    return {
        "update_id": update_id,
        "message": {
            "from": {"id": user, "is_bot": False},
            "chat": {"id": user if chat_type == "private" else -100, "type": chat_type},
            "text": text,
        },
    }


def test_telegram_allowlist_and_kill_survive_worker_restart() -> None:
    async def verify() -> None:
        settings = Settings.from_env({
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "TELEGRAM_BOT_TOKEN": _TOKEN,
            "TELEGRAM_ALLOWED_USER_IDS": str(_USER),
        })
        url = database_url(settings)
        engine = create_async_engine(url, hide_parameters=True)
        sessions = async_sessionmaker(engine)
        original: dict[str, Any]
        async with sessions() as session:
            initial_breaker = (await session.scalars(select(BuyBreaker))).one()
            original = {
                key: getattr(initial_breaker, key)
                for key in ("state", "changed_at", "source", "telegram_user_id")
            }

        async def worker(updates: list[dict[str, object]]) -> list[str]:
            replies: list[str] = []
            offsets: list[int | None] = []

            def fixture(request: httpx.Request) -> httpx.Response:
                assert request.url.host == "api.telegram.org"
                assert request.method == "POST"
                assert request.url.path.startswith(f"/bot{_TOKEN}/")
                body = json.loads(request.content)
                if request.url.path.endswith("/getMe"):
                    assert body == {}
                    result: object = {"id": _BOT_ID, "is_bot": True, "username": "test_mi_bot"}
                elif request.url.path.endswith("/getUpdates"):
                    assert body["allowed_updates"] == ["message"] and body["timeout"] > 0
                    offsets.append(body.get("offset"))
                    if len(offsets) > 1:
                        return httpx.Response(401, json={"ok": False, "description": _TOKEN})
                    result = updates
                else:
                    assert request.url.path.endswith("/sendMessage")
                    assert body["chat_id"] == _USER and body["text"].startswith("PAPER\n")
                    replies.append(body["text"])
                    result = {"message_id": 10}
                return httpx.Response(200, json={"ok": True, "result": result})

            worker_engine = create_async_engine(url, hide_parameters=True)
            try:
                async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
                    assert settings.telegram_bot_token is not None
                    client = TelegramClient(http, settings.telegram_bot_token)
                    with pytest.raises(TelegramError, match="HTTP 401") as error:
                        await poll(client, async_sessionmaker(worker_engine), settings)
                    assert _TOKEN not in str(error.value)
                assert offsets == [None, max(int(str(row["update_id"])) for row in updates) + 1]
                return replies
            finally:
                await worker_engine.dispose()

        try:
            denied = await worker([
                _message(1, "/kill", user=_STRANGER),
                _message(2, "/kill", chat_type="supergroup"),
                _message(3, "/kill@different_bot"),
            ])
            assert denied == []
            async with sessions() as session:
                assert await breaker_state(session) == original["state"]
                assert not (await session.scalars(select(TelegramCommand))).all()

            killed = await worker([
                _message(4, "/start"), _message(5, "/help"), _message(6, "/kill@Test_MI_Bot"),
            ])
            assert len(killed) == 3
            assert "Meme Intelligence" in killed[0] and "/status" in killed[1]
            assert "Buy breaker KILLED" in killed[2]

            restarted = await worker([_message(6, "/kill@Test_MI_Bot"), _message(7, "/status")])
            assert len(restarted) == 1 and "Buy breaker KILLED" in restarted[0]
            async with sessions() as session:
                saved = (await session.scalars(select(TelegramCommand).order_by(TelegramCommand.update_id))).all()
                assert [row.update_id for row in saved] == [4, 5, 6, 7]
                assert all(row.user_id == _USER for row in saved)
                breaker = await session.get(BuyBreaker, 1)
                assert breaker is not None and breaker.source == "telegram" and breaker.telegram_user_id == _USER

            # Server command runs with no Telegram credentials and preserves a stronger halt.
            server = Settings(database_url=settings.database_url)
            async with sessions.begin() as session:
                await session.execute(update(BuyBreaker).values(state="PAUSED"))
            await run(server, kill=True)
            async with sessions.begin() as session:
                breaker = await session.get(BuyBreaker, 1)
                assert breaker is not None and breaker.state == "KILLED" and breaker.source == "server"
                assert breaker.telegram_user_id is None
                breaker.state = "HALTED"
            await run(server, kill=True)
            async with sessions() as session:
                assert await breaker_state(session) == "HALTED"
        finally:
            try:
                async with sessions.begin() as session:
                    await session.execute(delete(TelegramCommand).where(TelegramCommand.bot_id == _BOT_ID))
                    await session.execute(update(BuyBreaker).where(BuyBreaker.id == 1).values(original))
            finally:
                await engine.dispose()

    asyncio.run(verify())
