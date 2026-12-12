from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import BuyBreaker


async def breaker_state(session: AsyncSession) -> str:
    return (await session.execute(select(BuyBreaker.state).where(BuyBreaker.id == 1))).scalar_one()


async def kill_buys(session: AsyncSession, *, user_id: int | None = None) -> str:
    source = "server" if user_id is None else "telegram"
    statement = (
        insert(BuyBreaker)
        .values(id=1, state="KILLED", source=source, telegram_user_id=user_id)
        .on_conflict_do_update(
            index_elements=[BuyBreaker.id],
            set_={"state": "KILLED", "changed_at": func.now(), "source": source, "telegram_user_id": user_id},
            where=BuyBreaker.state.in_(("NORMAL", "PAUSED")),
        )
        .returning(BuyBreaker.state)
    )
    state = (await session.execute(statement)).scalar_one_or_none()
    return state if state is not None else await breaker_state(session)
