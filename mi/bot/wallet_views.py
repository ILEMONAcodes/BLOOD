from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import Pool, Swap, Token, Wallet, WalletActivity, WalletScore

_LIMIT = 10


async def monitored_wallets(session: AsyncSession, addresses: tuple[str, ...]) -> str:
    if not addresses:
        return "No wallet monitoring addresses configured."

    recent = await session.execute(
        select(Swap.wallet_address, Swap.slot, Token.mint, WalletActivity.kind)
        .join(WalletActivity, WalletActivity.swap_id == Swap.id)
        .join(Pool, Pool.id == Swap.pool_id)
        .join(Token, Token.id == Pool.base_token_id)
        .where(Swap.wallet_address.in_(addresses[:_LIMIT]))
        .distinct(Swap.wallet_address)
        .order_by(Swap.wallet_address, Swap.slot.desc(), WalletActivity.observed_at.desc(), Swap.id)
    )
    latest = {address: (slot, mint, kind) for address, slot, mint, kind in recent.tuples()}
    lines = ["Monitored wallets · latest recorded activity"]
    for address in addresses[:_LIMIT]:
        entry = latest.get(address)
        if entry is None:
            lines.append(f"{address}\nNo activity recorded.")
            continue
        slot, mint, kind = entry
        lines.append(f"{address}\n{kind.replace('_', ' ')} · {mint}\nSlot {slot}")
    if len(addresses) > _LIMIT:
        lines.append(f"Showing {_LIMIT} of {len(addresses)} configured wallets.")
    return "\n\n".join(lines)


async def top_wallets(session: AsyncSession) -> str:
    newest = (await session.scalars(
        select(WalletScore).where(WalletScore.as_of <= func.now())
        .order_by(WalletScore.as_of.desc(), WalletScore.observed_at.desc(), WalletScore.id.desc()).limit(1)
    )).one_or_none()
    if newest is None:
        return "No wallet research score evaluation recorded."
    cohort = newest.report.get("cohort")
    if not isinstance(cohort, list) or not all(isinstance(address, str) for address in cohort):
        return "The latest wallet research cohort is unavailable."

    latest = (
        select(Wallet.address, WalletScore.score)
        .join(WalletScore, WalletScore.wallet_id == Wallet.id)
        .where(
            Wallet.address.in_(cohort), WalletScore.as_of == newest.as_of,
            WalletScore.start_slot == newest.start_slot, WalletScore.end_slot == newest.end_slot,
            WalletScore.formula_version == newest.formula_version, WalletScore.report["cohort"] == cohort,
        )
        .distinct(Wallet.address)
        .order_by(Wallet.address, WalletScore.observed_at.desc(), WalletScore.id.desc())
        .subquery()
    )
    rows = (await session.execute(
        select(latest.c.address, latest.c.score)
        .where(latest.c.score.is_not(None))
        .order_by(latest.c.score.desc(), latest.c.address)
        .limit(_LIMIT)
    )).all()
    heading = f"Wallet research scores · {newest.formula_version} · {newest.as_of:%Y-%m-%d %H:%M UTC}"
    if not rows:
        return f"{heading}\nNo eligible wallets in the latest cohort."
    return "\n".join([heading, *(f"{index}. {address} · {score:.2f}" for index, (address, score) in enumerate(rows, 1))])
