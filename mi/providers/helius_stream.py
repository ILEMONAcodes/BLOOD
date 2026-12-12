import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from urllib.parse import urlencode

from pydantic import SecretStr
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

_WS_URL = "wss://mainnet.helius-rpc.com/"
# WebSocket debug output includes the handshake path and its API key.
_WIRE_LOGGER = logging.Logger("mi.helius.wire", level=logging.CRITICAL + 1)


class SubscriptionDisconnected(RuntimeError):
    """The subscription can be retried after backoff."""


class SubscriptionRejected(RuntimeError):
    """Helius rejected the subscription configuration."""


@dataclass(frozen=True, slots=True)
class SignatureEvent:
    signature: str
    slot: int
    failed: bool


class HeliusLogs:
    def __init__(self, key: SecretStr) -> None:
        if not key.get_secret_value():
            raise ValueError(
                "HELIUS_API_KEY is required for Helius WebSocket subscriptions"
            )
        self._key = key

    @asynccontextmanager
    async def subscribe(
        self, address: str
    ) -> AsyncIterator[Callable[[], Awaitable[SignatureEvent]]]:
        query = urlencode({"api-key": self._key.get_secret_value()})
        try:
            async with connect(
                f"{_WS_URL}?{query}",
                open_timeout=10,
                close_timeout=5,
                logger=_WIRE_LOGGER,
            ) as socket:
                await socket.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "logsSubscribe",
                            "params": [
                                {"mentions": [address]},
                                {"commitment": "finalized"},
                            ],
                        }
                    )
                )
                reply = _message(await asyncio.wait_for(socket.recv(), timeout=10))
                subscription_id = reply.get("result")
                error = reply.get("error")
                if isinstance(error, dict) and error.get("code") == -32005:
                    raise SubscriptionDisconnected("Helius rate-limited logsSubscribe")
                if (
                    type(reply.get("id")) is not int
                    or reply["id"] != 1
                    or type(subscription_id) is not int
                    or subscription_id < 0
                    or "error" in reply
                ):
                    raise SubscriptionRejected("Helius rejected logsSubscribe")

                async def receive() -> SignatureEvent:
                    return _notification(_message(await socket.recv()), subscription_id)

                yield receive
        except InvalidStatus as error:
            status = error.response.status_code
            if status in (408, 429, 500, 502, 503, 504):
                raise SubscriptionDisconnected(
                    f"Helius WebSocket HTTP {status}"
                ) from None
            raise SubscriptionRejected(f"Helius WebSocket HTTP {status}") from None
        except (TimeoutError, OSError, WebSocketException):
            raise SubscriptionDisconnected("Helius WebSocket disconnected") from None


def _message(raw: str | bytes) -> dict[str, object]:
    try:
        message = json.loads(raw)
    except ValueError:
        raise SubscriptionDisconnected(
            "Helius WebSocket returned invalid JSON"
        ) from None
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise SubscriptionDisconnected("Helius WebSocket returned an invalid envelope")
    return message


def _notification(message: dict[str, object], subscription_id: int) -> SignatureEvent:
    params = message.get("params")
    if (
        message.get("method") != "logsNotification"
        or not isinstance(params, dict)
        or params.get("subscription") != subscription_id
    ):
        raise SubscriptionDisconnected("Unexpected Helius subscription notification")
    result = params.get("result")
    if not isinstance(result, dict):
        raise SubscriptionDisconnected("Helius notification is missing its result")
    context, value = result.get("context"), result.get("value")
    slot = context.get("slot") if isinstance(context, dict) else None
    signature = value.get("signature") if isinstance(value, dict) else None
    if (
        type(slot) is not int
        or slot < 0
        or not isinstance(signature, str)
        or not signature
        or not isinstance(value, dict)
        or "err" not in value
    ):
        raise SubscriptionDisconnected(
            "Helius notification is missing its signature, slot, or error status"
        )
    return SignatureEvent(signature, slot, value["err"] is not None)
