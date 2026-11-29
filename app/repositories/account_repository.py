import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Account


class AccountRepository:
    """Data access for accounts."""

    async def create(self, session: AsyncSession, customer_name: str) -> Account:
        account = Account(customer_name=customer_name)
        session.add(account)
        await session.flush()
        return account

    async def get_by_id(self, session: AsyncSession, account_id: uuid.UUID) -> Account | None:
        stmt = select(Account).where(Account.id == account_id)
        return await session.scalar(stmt)

    async def list_all(
        self,
        session: AsyncSession,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[Account], int]:
        count_stmt = select(func.count(Account.id))
        total = int((await session.scalar(count_stmt)) or 0)

        items_stmt = (
            select(Account)
            .order_by(Account.created_at.desc(), Account.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(await session.scalars(items_stmt))
        return items, total

    async def get_by_id_for_update(
        self, session: AsyncSession, account_id: uuid.UUID
    ) -> Account | None:
        """Fetch an account row acquiring a pessimistic row lock (FOR UPDATE)."""
        stmt = select(Account).where(Account.id == account_id).with_for_update()
        return await session.scalar(stmt)
