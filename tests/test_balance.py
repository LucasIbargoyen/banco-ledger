import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Account, EntryType, LedgerEntry


async def test_balance_empty_and_current(client: AsyncClient) -> None:
    acc_resp = await client.post("/accounts", json={"customer_name": "Carlos"})
    assert acc_resp.status_code == 201
    account_id = acc_resp.json()["id"]

    empty_bal = await client.get(f"/accounts/{account_id}/balance")
    assert empty_bal.status_code == 200
    body = empty_bal.json()
    assert body["account_id"] == account_id
    assert body["balance_cents"] == 0
    assert body["as_of"].endswith("Z")

    await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "c1"},
        json={"entry_type": "CREDIT", "amount_cents": 2500},
    )
    await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "d1"},
        json={"entry_type": "DEBIT", "amount_cents": 900},
    )

    bal_resp = await client.get(f"/accounts/{account_id}/balance")
    assert bal_resp.status_code == 200
    assert bal_resp.json()["balance_cents"] == 1600


async def test_balance_historical_at_with_timezones(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    t1 = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    t2 = t1 + timedelta(hours=1)
    t3 = t2 + timedelta(hours=1)

    async with session_factory() as session, session.begin():
        account = Account(customer_name="Historico")
        session.add(account)
        await session.flush()
        account_id = account.id

        session.add_all(
            [
                LedgerEntry(
                    account_id=account_id,
                    entry_type=EntryType.CREDIT,
                    amount_cents=1000,
                    idempotency_key="h1",
                    created_at=t1,
                ),
                LedgerEntry(
                    account_id=account_id,
                    entry_type=EntryType.CREDIT,
                    amount_cents=500,
                    idempotency_key="h2",
                    created_at=t2,
                ),
                LedgerEntry(
                    account_id=account_id,
                    entry_type=EntryType.DEBIT,
                    amount_cents=300,
                    idempotency_key="h3",
                    created_at=t3,
                ),
            ]
        )

    before_t1 = (t1 - timedelta(minutes=1)).isoformat()
    resp_before = await client.get(f"/accounts/{account_id}/balance", params={"at": before_t1})
    assert resp_before.status_code == 200
    assert resp_before.json()["balance_cents"] == 0

    # 09:00:00-03:00 == 12:00:00Z (exact t1 boundary, inclusive)
    resp_t1_offset = await client.get(
        f"/accounts/{account_id}/balance",
        params={"at": "2026-11-28T09:00:00-03:00"},
    )
    assert resp_t1_offset.status_code == 200
    assert resp_t1_offset.json()["balance_cents"] == 1000
    assert resp_t1_offset.json()["as_of"] == "2026-11-28T12:00:00Z"

    between_t2_t3 = (t2 + timedelta(minutes=30)).isoformat()
    resp_t2 = await client.get(f"/accounts/{account_id}/balance", params={"at": between_t2_t3})
    assert resp_t2.status_code == 200
    assert resp_t2.json()["balance_cents"] == 1500

    resp_now = await client.get(f"/accounts/{account_id}/balance")
    assert resp_now.status_code == 200
    assert resp_now.json()["balance_cents"] == 1200


async def test_balance_not_found_and_invalid_at(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    resp_missing = await client.get(f"/accounts/{missing_id}/balance")
    assert resp_missing.status_code == 404

    acc_resp = await client.post("/accounts", json={"customer_name": "Validacao"})
    account_id = acc_resp.json()["id"]

    resp_bad_date = await client.get(f"/accounts/{account_id}/balance", params={"at": "not-a-date"})
    assert resp_bad_date.status_code == 422
