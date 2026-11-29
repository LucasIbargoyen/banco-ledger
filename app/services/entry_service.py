import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EntryType, LedgerEntry
from app.db.retry import run_with_db_retry
from app.repositories.account_repository import AccountRepository
from app.repositories.entry_repository import EntryRepository
from app.schemas.common import ensure_utc
from app.schemas.entries import EntryCreate
from app.services.exceptions import (
    AccountNotFoundError,
    IdempotencyConflictError,
    InsufficientFundsError,
)


def _matches_payload(existing: LedgerEntry, payload: EntryCreate) -> bool:
    return (
        existing.entry_type == payload.entry_type
        and existing.amount_cents == payload.amount_cents
        and existing.description == payload.description
        and existing.reverses_entry_id is None
    )


class EntryService:
    """Business operations for append-only ledger entries and balance queries."""

    def __init__(
        self,
        session: AsyncSession,
        account_repo: AccountRepository | None = None,
        entry_repo: EntryRepository | None = None,
    ) -> None:
        self._session = session
        self._account_repo = account_repo or AccountRepository()
        self._entry_repo = entry_repo or EntryRepository()

    async def create_entry(
        self,
        account_id: uuid.UUID,
        idempotency_key: str,
        payload: EntryCreate,
    ) -> tuple[LedgerEntry, bool]:
        """Create a credit or debit entry inside a pessimistic-locked transaction.

        Returns (entry, created) where created is False on an idempotent replay.
        """

        async def _op() -> tuple[LedgerEntry, bool]:
            async with self._session.begin():
                # Lock the account row first so concurrent retries with the same
                # Idempotency-Key serialize cleanly before checking idempotency/balance.
                account = await self._account_repo.get_by_id_for_update(self._session, account_id)
                if account is None:
                    raise AccountNotFoundError(account_id)

                existing = await self._entry_repo.get_by_idempotency_key(
                    self._session, account_id, idempotency_key
                )
                if existing is not None:
                    if not _matches_payload(existing, payload):
                        raise IdempotencyConflictError(idempotency_key)
                    return existing, False

                if payload.entry_type == EntryType.DEBIT:
                    current_balance = await self._entry_repo.calculate_balance(
                        self._session, account_id
                    )
                    if current_balance < payload.amount_cents:
                        raise InsufficientFundsError(
                            account_id=account_id,
                            available_cents=current_balance,
                            requested_cents=payload.amount_cents,
                        )

                entry = await self._entry_repo.create(
                    self._session,
                    account_id=account_id,
                    entry_type=payload.entry_type,
                    amount_cents=payload.amount_cents,
                    idempotency_key=idempotency_key,
                    description=payload.description,
                )
                return entry, True

        return await run_with_db_retry(_op)

    async def get_balance(
        self,
        account_id: uuid.UUID,
        at: datetime | None = None,
    ) -> tuple[int, datetime]:
        """Return account balance in cents at a given instant (or current UTC time)."""
        as_of = ensure_utc(at) if at is not None else datetime.now(UTC)

        async def _op() -> tuple[int, datetime]:
            async with self._session.begin():
                account = await self._account_repo.get_by_id(self._session, account_id)
                if account is None:
                    raise AccountNotFoundError(account_id)

                balance_cents = await self._entry_repo.calculate_balance(
                    self._session,
                    account_id,
                    as_of=as_of if at is not None else None,
                )
                return balance_cents, as_of

        return await run_with_db_retry(_op)

    async def list_entries(
        self,
        account_id: uuid.UUID,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[LedgerEntry], int]:
        """Return paginated ledger entries for an account."""

        async def _op() -> tuple[list[LedgerEntry], int]:
            async with self._session.begin():
                account = await self._account_repo.get_by_id(self._session, account_id)
                if account is None:
                    raise AccountNotFoundError(account_id)

                return await self._entry_repo.list_by_account(
                    self._session,
                    account_id,
                    limit=limit,
                    offset=offset,
                )

        return await run_with_db_retry(_op)
