import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings
from app.db.base import Base
from app.db.models import Account, LedgerEntry
from app.db.session import get_session
from app.main import app


def _postgres_test_url() -> str:
    explicit = os.getenv("TEST_DATABASE_URL")
    if explicit:
        return explicit
    if settings.database_url.startswith("postgresql+asyncpg"):
        return settings.database_url
    return "postgresql+asyncpg://bank:bank@localhost:5433/bank"


@pytest.fixture
async def pg_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(
        _postgres_test_url(),
        pool_size=15,
        max_overflow=10,
        connect_args={"timeout": 2, "command_timeout": 5},
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await engine.dispose()
        if os.getenv("REQUIRE_POSTGRES_TESTS") == "1":
            raise AssertionError(f"PostgreSQL required for concurrency tests: {exc}") from exc
        pytest.skip(f"PostgreSQL not reachable ({type(exc).__name__}); skipping concurrency tests")

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def pg_created_accounts(pg_engine: AsyncEngine) -> AsyncIterator[list[uuid.UUID]]:
    created_ids: list[uuid.UUID] = []
    yield created_ids
    if created_ids:
        session_factory = async_sessionmaker(pg_engine, expire_on_commit=False)
        async with session_factory() as cleanup_session, cleanup_session.begin():
            await cleanup_session.execute(
                delete(LedgerEntry).where(LedgerEntry.account_id.in_(created_ids))
            )
            await cleanup_session.execute(delete(Account).where(Account.id.in_(created_ids)))


@pytest.fixture
async def pg_client(pg_engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    session_factory = async_sessionmaker(pg_engine, expire_on_commit=False)

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": settings.api_key},
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def _create_account(client: AsyncClient, created_ids: list[uuid.UUID], name: str) -> str:
    resp = await client.post("/accounts", json={"customer_name": name})
    assert resp.status_code == 201
    account_id = str(resp.json()["id"])
    created_ids.append(uuid.UUID(account_id))
    return account_id


async def test_concurrent_debits_never_overdraw_account(
    pg_client: AsyncClient,
    pg_created_accounts: list[uuid.UUID],
) -> None:
    account_id = await _create_account(pg_client, pg_created_accounts, "Concurrency Debits")

    credit_resp = await pg_client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "pg-seed-1"},
        json={"entry_type": "CREDIT", "amount_cents": 10_000},
    )
    assert credit_resp.status_code == 201

    responses = await asyncio.gather(
        *[
            pg_client.post(
                f"/accounts/{account_id}/entries",
                headers={"Idempotency-Key": f"pg-deb-{i}"},
                json={"entry_type": "DEBIT", "amount_cents": 3_000},
            )
            for i in range(10)
        ]
    )

    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 3
    assert statuses.count(422) == 7

    balance_resp = await pg_client.get(f"/accounts/{account_id}/balance")
    assert balance_resp.status_code == 200
    assert balance_resp.json()["balance_cents"] == 1_000


async def test_concurrent_same_idempotency_key_creates_single_entry(
    pg_client: AsyncClient,
    pg_created_accounts: list[uuid.UUID],
) -> None:
    account_id = await _create_account(pg_client, pg_created_accounts, "Concurrency Idem")

    await pg_client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "pg-seed-2"},
        json={"entry_type": "CREDIT", "amount_cents": 10_000},
    )

    responses = await asyncio.gather(
        *[
            pg_client.post(
                f"/accounts/{account_id}/entries",
                headers={"Idempotency-Key": "pg-same-key"},
                json={"entry_type": "DEBIT", "amount_cents": 2_500, "description": "Parallel"},
            )
            for _ in range(10)
        ]
    )

    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 1
    assert statuses.count(200) == 9

    entry_ids = {r.json()["id"] for r in responses}
    assert len(entry_ids) == 1

    balance_resp = await pg_client.get(f"/accounts/{account_id}/balance")
    assert balance_resp.status_code == 200
    assert balance_resp.json()["balance_cents"] == 7_500


async def test_concurrent_credits_and_debits_preserve_exact_balance(
    pg_client: AsyncClient,
    pg_created_accounts: list[uuid.UUID],
) -> None:
    account_id = await _create_account(pg_client, pg_created_accounts, "Concurrency Mixed")

    await pg_client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "pg-seed-3"},
        json={"entry_type": "CREDIT", "amount_cents": 5_000},
    )

    credit_tasks = [
        pg_client.post(
            f"/accounts/{account_id}/entries",
            headers={"Idempotency-Key": f"pg-mix-c-{i}"},
            json={"entry_type": "CREDIT", "amount_cents": 1_000},
        )
        for i in range(5)
    ]
    debit_tasks = [
        pg_client.post(
            f"/accounts/{account_id}/entries",
            headers={"Idempotency-Key": f"pg-mix-d-{i}"},
            json={"entry_type": "DEBIT", "amount_cents": 500},
        )
        for i in range(5)
    ]
    responses = await asyncio.gather(*(credit_tasks + debit_tasks))
    assert all(r.status_code == 201 for r in responses)

    balance_resp = await pg_client.get(f"/accounts/{account_id}/balance")
    assert balance_resp.status_code == 200
    assert balance_resp.json()["balance_cents"] == 7_500
