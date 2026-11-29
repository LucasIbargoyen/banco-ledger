import uuid
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EntryType, LedgerEntry


class EntryRepository:
    """Data access for append-only ledger entries."""

    async def get_by_idempotency_key(
        self,
        session: AsyncSession,
        account_id: uuid.UUID,
        idempotency_key: str,
    ) -> LedgerEntry | None:
        stmt = select(LedgerEntry).where(
            LedgerEntry.account_id == account_id,
            LedgerEntry.idempotency_key == idempotency_key,
        )
        return await session.scalar(stmt)

    async def calculate_balance(
        self,
        session: AsyncSession,
        account_id: uuid.UUID,
        as_of: datetime | None = None,
    ) -> int:
        signed_amount = case(
            (LedgerEntry.entry_type == EntryType.CREDIT, LedgerEntry.amount_cents),
            else_=-LedgerEntry.amount_cents,
        )
        stmt = select(func.coalesce(func.sum(signed_amount), 0)).where(
            LedgerEntry.account_id == account_id
        )
        if as_of is not None:
            stmt = stmt.where(LedgerEntry.created_at <= as_of)
        raw_total = await session.scalar(stmt)
        return int(raw_total or 0)

    async def list_by_account(
        self,
        session: AsyncSession,
        account_id: uuid.UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[LedgerEntry], int]:
        count_stmt = select(func.count(LedgerEntry.id)).where(LedgerEntry.account_id == account_id)
        total = int((await session.scalar(count_stmt)) or 0)

        items_stmt = (
            select(LedgerEntry)
            .where(LedgerEntry.account_id == account_id)
            .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(await session.scalars(items_stmt))
        return items, total

    async def create(
        self,
        session: AsyncSession,
        *,
        account_id: uuid.UUID,
        entry_type: EntryType,
        amount_cents: int,
        idempotency_key: str,
        description: str | None = None,
        reverses_entry_id: uuid.UUID | None = None,
    ) -> LedgerEntry:
        entry = LedgerEntry(
            account_id=account_id,
            entry_type=entry_type,
            amount_cents=amount_cents,
            idempotency_key=idempotency_key,
            description=description,
            reverses_entry_id=reverses_entry_id,
        )
        session.add(entry)
        await session.flush()
        return entry
