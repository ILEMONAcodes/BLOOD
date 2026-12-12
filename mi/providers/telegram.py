"""Telegram Bot API transport with credential-free errors."""

import re
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import SecretStr


class TelegramError(RuntimeError):
    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class BotIdentity:
    id: int
    username: str


@dataclass(frozen=True, slots=True)
class Update:
    id: int
    message: object


def telegram_id(value: object) -> bool:
    return type(value) is int and 0 < value < 2**52


class TelegramClient:
    def __init__(self, http: httpx.AsyncClient, token: SecretStr) -> None:
        value = token.get_secret_value()
        if re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", value) is None:
            raise ValueError("TELEGRAM_BOT_TOKEN has an invalid format")
        self._url = f"https://api.telegram.org/bot{value}"
        self._http = http

    async def _call(
        self,
        method: Literal["getMe", "getUpdates", "sendMessage"],
        payload: dict[str, object],
    ) -> object:
        try:
            response = await self._http.post(
                f"{self._url}/{method}", json=payload, follow_redirects=False,
            )
        except httpx.RequestError:
            raise TelegramError("Telegram request failed", retry_after=3) from None

        try:
            body = response.json()
        except (ValueError, RecursionError):
            body = None
        status = response.status_code
        if status == 200 and isinstance(body, dict) and body.get("ok") is True and "result" in body:
            return body["result"]

        if isinstance(body, dict) and type(body.get("error_code")) is int and status == 200:
            status = body["error_code"]
        retry_after = None
        if status == 429:
            parameters = body.get("parameters") if isinstance(body, dict) else None
            seconds = parameters.get("retry_after") if isinstance(parameters, dict) else None
            retry_after = seconds if type(seconds) is int and 0 < seconds <= 86_400 else 3
        elif status >= 500:
            retry_after = 3
        raise TelegramError(f"Telegram {method} failed (HTTP {status})", retry_after=retry_after)

    async def identity(self) -> BotIdentity:
        profile = await self._call("getMe", {})
        if (
            not isinstance(profile, dict) or profile.get("is_bot") is not True
            or not telegram_id(profile.get("id")) or not isinstance(profile.get("username"), str)
        ):
            raise TelegramError("Telegram returned an invalid bot identity")
        return BotIdentity(profile["id"], profile["username"])

    async def updates(self, offset: int | None) -> list[Update]:
        payload: dict[str, object] = {"timeout": 25, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        result = await self._call("getUpdates", payload)
        if not isinstance(result, list):
            raise TelegramError("Telegram returned invalid updates")
        updates = []
        for row in result:
            if not isinstance(row, dict) or not telegram_id(row.get("update_id")):
                raise TelegramError("Telegram returned an invalid update ID")
            updates.append(Update(row["update_id"], row.get("message")))
        return sorted(updates, key=lambda update: update.id)

    async def reply(self, chat_id: int, text: str) -> None:
        await self._call("sendMessage", {"chat_id": chat_id, "text": text})
