"""Consume the finalized signature stream with one archival consumer group."""

from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import ResponseError

_GROUP = "wallet-monitor"
_BATCH = 10
_ACK_AND_RELEASE = """
if not redis.acl_check_cmd('XDEL', KEYS[1], ARGV[2]) then
    return redis.error_reply('Wallet monitor needs permission to release archived entries')
end
local acknowledged = redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
if acknowledged == 1 then
    redis.call('XDEL', KEYS[1], ARGV[2])
end
return acknowledged
"""

StreamEntry = tuple[str, dict[str, str]]


class SignatureConsumer:
    def __init__(self, redis: Redis, stream_key: str, *, claim_idle_ms: int = 120_000) -> None:
        self._redis = redis
        self.stream_key = stream_key
        self._consumer = uuid4().hex
        self._claim_idle_ms = claim_idle_ms
        self._claim_from = "0-0"
        self._ack = redis.register_script(_ACK_AND_RELEASE)

    async def initialize(self) -> None:
        try:
            await self._redis.xgroup_create(self.stream_key, _GROUP, id="0-0", mkstream=True)
        except ResponseError as error:
            if not str(error).startswith("BUSYGROUP"):
                raise

    async def read(self, *, block_ms: int = 2_000) -> list[StreamEntry]:
        cursor, reclaimed, deleted = await self._redis.xautoclaim(
            self.stream_key, _GROUP, self._consumer, self._claim_idle_ms, self._claim_from, count=_BATCH,
        )
        self._claim_from = cursor
        if deleted:
            raise RuntimeError("Pending wallet feed entries were removed before archival")
        if reclaimed:
            entries: list[StreamEntry] = reclaimed
            return entries
        response = await self._redis.xreadgroup(
            _GROUP, self._consumer, {self.stream_key: ">"}, count=_BATCH, block=block_ms,
        )
        fresh: list[StreamEntry] = response[0][1] if response else []
        return fresh

    async def release(self, entry_id: str) -> None:
        await self._ack(keys=[self.stream_key], args=[_GROUP, entry_id])
