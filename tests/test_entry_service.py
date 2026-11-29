import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Account, EntryType, LedgerEntry
from app.db.retry import run_with_db_retry
from app.db.session import _build_connect_args
from app.repositories.account_repository import AccountRepository
from app.repositories.entry_repository import EntryRepository
from app.schemas.accounts import AccountCreate
from app.schemas.entries import EntryCreate
from app.services.account_service import AccountService
from app.services.entry_service import EntryService
from app.services.exceptions import (
    AccountNotFoundError,
    IdempotencyConflictError,
    InsufficientFundsError,
)


async def test_account_and_entry_service_flow_and_exceptions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        account = await AccountService(session).create_account(AccountCreate(customer_name="Ana"))

    async with session_factory() as session:
        fetched = await AccountService(session).get_account(account.id)
        assert fetched.id == account.id

    async with session_factory() as session:
        with pytest.raises(AccountNotFoundError):
            await AccountService(session).get_account(uuid.uuid4())

    async with session_factory() as session:
        entry, created = await EntryService(session).create_entry(
            account.id,
            "svc-1",
            EntryCreate(entry_type=EntryType.CREDIT, amount_cents=2000, description="Salary"),
        )
        assert created is True
        assert entry.amount_cents == 2000

    async with session_factory() as session:
        replay, created = await EntryService(session).create_entry(
            account.id,
            "svc-1",
            EntryCreate(entry_type=EntryType.CREDIT, amount_cents=2000, description="Salary"),
        )
        assert created is False
        assert replay.id == entry.id

    async with session_factory() as session:
        with pytest.raises(IdempotencyConflictError):
            await EntryService(session).create_entry(
                account.id,
                "svc-1",
                EntryCreate(entry_type=EntryType.CREDIT, amount_cents=2500, description="Salary"),
            )

    async with session_factory() as session:
        with pytest.raises(InsufficientFundsError) as exc_info:
            await EntryService(session).create_entry(
                account.id,
                "svc-2",
                EntryCreate(entry_type=EntryType.DEBIT, amount_cents=3000),
            )
        assert exc_info.value.available_cents == 2000
        assert exc_info.value.requested_cents == 3000

    async with session_factory() as session:
        balance, _ = await EntryService(session).get_balance(account.id)
        assert balance == 2000

    async with session_factory() as session:
        entries, total = await EntryService(session).list_entries(account.id, limit=10, offset=0)
        assert total == 1
        assert len(entries) == 1

    missing_id = uuid.uuid4()
    async with session_factory() as session:
        with pytest.raises(AccountNotFoundError):
            await EntryService(session).create_entry(
                missing_id,
                "svc-missing",
                EntryCreate(entry_type=EntryType.CREDIT, amount_cents=100),
            )

    async with session_factory() as session:
        with pytest.raises(AccountNotFoundError):
            await EntryService(session).get_balance(missing_id)

    async with session_factory() as session:
        with pytest.raises(AccountNotFoundError):
            await EntryService(session).list_entries(missing_id)


async def test_entry_service_acquires_for_update_lock_before_idempotency_and_balance(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    call_order: list[str] = []

    class SpyAccountRepo(AccountRepository):
        async def get_by_id_for_update(
            self, session: AsyncSession, account_id: uuid.UUID
        ) -> Account | None:
            call_order.append("lock_account")
            return await super().get_by_id_for_update(session, account_id)

    class SpyEntryRepo(EntryRepository):
        async def get_by_idempotency_key(
            self, session: AsyncSession, account_id: uuid.UUID, idempotency_key: str
        ) -> LedgerEntry | None:
            call_order.append("check_idempotency")
            return await super().get_by_idempotency_key(session, account_id, idempotency_key)

        async def calculate_balance(
            self, session: AsyncSession, account_id: uuid.UUID, as_of: object = None
        ) -> int:
            call_order.append("calculate_balance")
            return await super().calculate_balance(session, account_id)

    async with session_factory() as session:
        account = await AccountService(session).create_account(AccountCreate(customer_name="Spy"))

    async with session_factory() as session:
        service = EntryService(session, account_repo=SpyAccountRepo(), entry_repo=SpyEntryRepo())
        await service.create_entry(
            account.id,
            "spy-c1",
            EntryCreate(entry_type=EntryType.CREDIT, amount_cents=500),
        )
        assert call_order == ["lock_account", "check_idempotency"]

    call_order.clear()
    async with session_factory() as session:
        service = EntryService(session, account_repo=SpyAccountRepo(), entry_repo=SpyEntryRepo())
        await service.create_entry(
            account.id,
            "spy-d1",
            EntryCreate(entry_type=EntryType.DEBIT, amount_cents=200),
        )
        assert call_order == ["lock_account", "check_idempotency", "calculate_balance"]


async def test_db_connect_args_and_retry_exhaustion() -> None:
    pg_args = _build_connect_args("postgresql+asyncpg://user:pass@db:5432/bank")
    assert "timeout" in pg_args
    assert "command_timeout" in pg_args
    assert _build_connect_args("sqlite+aiosqlite:///:memory:") == {}

    attempts = 0

    async def always_timeout() -> None:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("db timeout")

    with pytest.raises(TimeoutError):
        await run_with_db_retry(always_timeout, max_attempts=2, base_delay_seconds=0.001)
    assert attempts == 2
