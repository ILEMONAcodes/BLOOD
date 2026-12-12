from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import ObservedRecord


async def insert_once(
    session: AsyncSession, model: type[ObservedRecord], /, **values: object
) -> UUID | None:
    """Return the new UUID, or None for a replay. The caller owns the transaction."""
    statement = (
        insert(model)
        .values(values)
        .on_conflict_do_nothing(constraint=model.identity_constraint)
        .returning(model.id)
    )
    return (await session.execute(statement)).scalar_one_or_none()
