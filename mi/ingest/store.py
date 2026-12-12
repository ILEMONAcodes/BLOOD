import json
from dataclasses import dataclass

from redis.asyncio import Redis

from mi.providers.helius_stream import SignatureEvent

_PUBLISH = """
if redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
if redis.call('XLEN', KEYS[1]) >= tonumber(ARGV[1]) then return -1 end

-- Lua errors don't roll back preceding writes. Release the marker on XADD failure.
if not redis.acl_check_cmd('DEL', KEYS[2]) then
    return redis.error_reply('Ingest producer needs permission to release its marker')
end
redis.call('SET', KEYS[2], '1')
local id = redis.pcall('XADD', KEYS[1], '*', 'signature', ARGV[2], 'slot', ARGV[3],
    'failed', ARGV[4], 'source', 'helius', 'commitment', 'finalized')
if type(id) == 'table' and id.err then
    redis.call('DEL', KEYS[2])
    return id
end
return 1
"""

_ADVANCE = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2])
return 1
"""


class IngestBacklogFull(RuntimeError):
    """Redis is full of pending signatures, so no event or cursor was dropped."""


@dataclass(frozen=True, slots=True)
class Cursor:
    slot: int
    signature: str | None = None

    def encode(self) -> str:
        return json.dumps([self.slot, self.signature], separators=(",", ":"))


class RedisIngestStore:
    def __init__(
        self, client: Redis, capacity: int, *, namespace: str = "mi:{ingest}"
    ) -> None:
        if capacity < 1:
            raise ValueError("Ingest stream capacity must be positive")
        self._client = client
        self._capacity = capacity
        self._namespace = namespace
        self.stream_key = f"{namespace}:signatures"
        self._publish = client.register_script(_PUBLISH)
        self._advance = client.register_script(_ADVANCE)

    def _cursor_key(self, address: str) -> str:
        return f"{self._namespace}:cursor:{address}"

    async def cursor(self, address: str) -> Cursor | None:
        value = await self._client.get(self._cursor_key(address))
        if value is None:
            return None
        try:
            slot, signature = json.loads(value)
        except (TypeError, ValueError):
            raise RuntimeError("Invalid stored ingest cursor") from None
        if (
            type(slot) is not int
            or slot < 0
            or (
                signature is not None
                and (not isinstance(signature, str) or not signature)
            )
        ):
            raise RuntimeError("Invalid stored ingest cursor")
        return Cursor(slot, signature)

    async def initialize(self, address: str, cursor: Cursor) -> None:
        await self._client.set(self._cursor_key(address), cursor.encode(), nx=True)

    async def advance(self, address: str, previous: Cursor, current: Cursor) -> None:
        await self._advance(
            keys=[self._cursor_key(address)], args=[previous.encode(), current.encode()]
        )

    async def publish(self, event: SignatureEvent) -> None:
        result = await self._publish(
            keys=[self.stream_key, f"{self._namespace}:seen:{event.signature}"],
            args=[self._capacity, event.signature, event.slot, int(event.failed)],
        )
        if result == -1:
            raise IngestBacklogFull(
                "Ingest stream is full and undelivered events were retained"
            )
        if result not in (0, 1):
            raise RuntimeError("Unexpected Redis ingest result")
