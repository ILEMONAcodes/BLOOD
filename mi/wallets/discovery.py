import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mi.db.models import Pool, Swap, Token, Venue, Wallet, WalletCandidateSource
from mi.db.repositories import insert_once
from mi.decode.pump import DecodedSwap, DecodeError, decode_transaction
from mi.decode.pump_layouts import PUMP, PUMP_SWAP, WRAPPED_SOL
from mi.providers.helius import HeliusClient

_LOG = logging.getLogger(__name__)
_ONCHAIN = "helius_finalized_swap"
_LEADERBOARD = "public_leaderboard"
_VENUES = {PUMP: "Pump.fun", PUMP_SWAP: "PumpSwap"}


async def _record_candidate(
    session: AsyncSession,
    address: str,
    *,
    swap_id: UUID | None = None,
    reference: str | None = None,
) -> bool:
    source = _ONCHAIN if swap_id is not None else _LEADERBOARD
    confidence = Decimal(swap_id is not None)
    wallet_id = await insert_once(session, Wallet, address=address, source=source, confidence=confidence)
    if wallet_id is None:
        wallet_id = (await session.execute(select(Wallet.id).where(Wallet.address == address))).scalar_one()
    evidence_id = await insert_once(
        session, WalletCandidateSource, wallet_id=wallet_id, source=source, confidence=confidence,
        swap_id=swap_id, reference=reference,
    )
    return evidence_id is not None


async def record_leaderboard_candidate(session: AsyncSession, address: str, reference: str) -> bool:
    return await _record_candidate(session, address, reference=reference)


async def _token_id(session: AsyncSession, mint: str, token_program: str | None = None) -> UUID:
    result = await insert_once(
        session, Token, mint=mint, token_program=token_program, source=_ONCHAIN, confidence=Decimal(1),
    )
    if result is not None:
        return result
    token = (await session.scalars(select(Token).where(Token.mint == mint))).one()
    if token.token_program is not None and token_program is not None and token.token_program != token_program:
        raise ValueError("Stored token program conflicts with swap evidence")
    return token.id


async def store_finalized_swap(session: AsyncSession, swap: DecodedSwap) -> UUID:
    provenance = {"source": _ONCHAIN, "confidence": Decimal(1)}
    base_id = await _token_id(session, swap.mint, swap.token_program)
    quote_id = await _token_id(session, WRAPPED_SOL)
    venue_id = await insert_once(
        session, Venue, program_id=swap.program, name=_VENUES[swap.program], **provenance,
    )
    if venue_id is None:
        venue_id = (await session.execute(select(Venue.id).where(Venue.program_id == swap.program))).scalar_one()

    pool_id = await insert_once(
        session, Pool, address=swap.pool, venue_id=venue_id,
        base_token_id=base_id, quote_token_id=quote_id, **provenance,
    )
    if pool_id is None:
        pool = (await session.scalars(select(Pool).where(Pool.address == swap.pool))).one()
        if (pool.venue_id, pool.base_token_id, pool.quote_token_id) != (venue_id, base_id, quote_id):
            raise ValueError("Stored pool identity conflicts with swap evidence")
        pool_id = pool.id

    location = swap.location
    block_time = datetime.fromtimestamp(location.block_time, UTC) if location.block_time is not None else None
    swap_id = await insert_once(
        session, Swap, signature=location.signature, instruction_index=location.instruction_index,
        inner_index=location.inner_index, slot=location.slot, wallet_address=swap.wallet, block_time=block_time,
        pool_id=pool_id, side=swap.side, base_amount=swap.base_amount, quote_amount=swap.quote_amount,
        **provenance,
    )
    if swap_id is None:
        stored = (await session.scalars(select(Swap).where(
            Swap.signature == location.signature, Swap.instruction_index == location.instruction_index,
            Swap.inner_index == location.inner_index,
        ))).one()
        if (
            stored.wallet_address, stored.pool_id, stored.slot, stored.side, stored.base_amount, stored.quote_amount
        ) != (swap.wallet, pool_id, location.slot, swap.side, swap.base_amount, swap.quote_amount):
            raise ValueError("Stored swap conflicts with finalized transaction")
        swap_id = stored.id
    return swap_id


async def record_swap_candidate(session: AsyncSession, swap: DecodedSwap) -> bool:
    swap_id = await store_finalized_swap(session, swap)
    return await _record_candidate(session, swap.wallet, swap_id=swap_id)


async def discover_in_pool(
    sessions: async_sessionmaker[AsyncSession],
    helius: HeliusClient,
    *,
    mint: str,
    pool: str,
    limit: int,
) -> tuple[int, int]:
    """Return the count of new evidence rows and transactions with incomplete evidence."""
    signatures = await helius.get_signatures_for_address(pool, limit=limit)
    new_evidence = incomplete = 0
    for row in signatures:
        if row["err"] is not None:
            continue
        signature = row["signature"]
        assert isinstance(signature, str)
        transaction = await helius.get_transaction(signature)
        if transaction is None:
            _LOG.warning("Finalized transaction unavailable for %s", signature)
            incomplete += 1
            continue
        wire = transaction["transaction"]
        assert isinstance(wire, dict)
        returned = wire.get("signatures")
        if transaction["slot"] != row["slot"] or not isinstance(returned, list) or returned[:1] != [signature]:
            raise ValueError("Finalized transaction did not match the signature and slot")
        try:
            result = decode_transaction(transaction)
        except DecodeError:
            _LOG.warning("Transaction evidence could not be decoded for %s", signature)
            incomplete += 1
            continue
        if result.issues:
            _LOG.warning("Decoder reported %d unresolved instructions for %s", len(result.issues), signature)
            incomplete += 1
        for swap in result.swaps:
            if swap.mint == mint and swap.pool == pool:
                async with sessions.begin() as session:
                    new_evidence += await record_swap_candidate(session, swap)
    return new_evidence, incomplete
