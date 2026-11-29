import uuid

from httpx import AsyncClient


async def _create_account(client: AsyncClient, name: str = "Joao Souza") -> str:
    resp = await client.post("/accounts", json={"customer_name": name})
    assert resp.status_code == 201
    return str(resp.json()["id"])


async def test_credit_and_debit_entries(client: AsyncClient) -> None:
    account_id = await _create_account(client)

    credit_resp = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "dep-1"},
        json={"entry_type": "CREDIT", "amount_cents": 1500, "description": "  Deposito inicial "},
    )
    assert credit_resp.status_code == 201
    credit = credit_resp.json()
    assert credit["account_id"] == account_id
    assert credit["entry_type"] == "CREDIT"
    assert credit["amount_cents"] == 1500
    assert credit["idempotency_key"] == "dep-1"
    assert credit["reverses_entry_id"] is None
    assert credit["description"] == "Deposito inicial"

    debit_resp = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "deb-1"},
        json={"entry_type": "DEBIT", "amount_cents": 1500, "description": "Saque total"},
    )
    assert debit_resp.status_code == 201
    debit = debit_resp.json()
    assert debit["entry_type"] == "DEBIT"
    assert debit["amount_cents"] == 1500


async def test_debit_insufficient_funds_returns_422_and_does_not_persist(
    client: AsyncClient,
) -> None:
    account_id = await _create_account(client)

    await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "dep-1"},
        json={"entry_type": "CREDIT", "amount_cents": 500},
    )

    fail_resp = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "deb-over"},
        json={"entry_type": "DEBIT", "amount_cents": 800},
    )
    assert fail_resp.status_code == 422
    detail = fail_resp.json()["detail"]
    assert "available=500" in detail
    assert "requested=800" in detail

    # The same key can be reused because the previous failed entry was rolled back.
    ok_resp = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "deb-over"},
        json={"entry_type": "DEBIT", "amount_cents": 500},
    )
    assert ok_resp.status_code == 201


async def test_idempotency_replay_returns_original_entry_without_duplication(
    client: AsyncClient,
) -> None:
    account_id = await _create_account(client)

    first = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-1"},
        json={"entry_type": "CREDIT", "amount_cents": 1000, "description": "Pix"},
    )
    assert first.status_code == 201

    replay = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-1"},
        json={"entry_type": "CREDIT", "amount_cents": 1000, "description": "Pix"},
    )
    assert replay.status_code == 200
    assert replay.json() == first.json()

    # If credit had been duplicated (2000), this 1500 debit would pass; it must fail.
    debit = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-2"},
        json={"entry_type": "DEBIT", "amount_cents": 1500},
    )
    assert debit.status_code == 422


async def test_idempotency_conflict_returns_409(client: AsyncClient) -> None:
    account_id = await _create_account(client)

    first = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-conflict"},
        json={"entry_type": "CREDIT", "amount_cents": 1000, "description": "Pix"},
    )
    assert first.status_code == 201

    diff_amount = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-conflict"},
        json={"entry_type": "CREDIT", "amount_cents": 2000, "description": "Pix"},
    )
    assert diff_amount.status_code == 409

    diff_type = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-conflict"},
        json={"entry_type": "DEBIT", "amount_cents": 1000, "description": "Pix"},
    )
    assert diff_type.status_code == 409

    diff_desc = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "key-conflict"},
        json={"entry_type": "CREDIT", "amount_cents": 1000, "description": "Outro"},
    )
    assert diff_desc.status_code == 409


async def test_idempotency_key_is_scoped_per_account(client: AsyncClient) -> None:
    acc_a = await _create_account(client, "Cliente A")
    acc_b = await _create_account(client, "Cliente B")

    resp_a = await client.post(
        f"/accounts/{acc_a}/entries",
        headers={"Idempotency-Key": "shared-key"},
        json={"entry_type": "CREDIT", "amount_cents": 300},
    )
    resp_b = await client.post(
        f"/accounts/{acc_b}/entries",
        headers={"Idempotency-Key": "shared-key"},
        json={"entry_type": "CREDIT", "amount_cents": 500},
    )
    assert resp_a.status_code == 201
    assert resp_b.status_code == 201
    assert resp_a.json()["id"] != resp_b.json()["id"]


async def test_entry_validation_and_missing_account(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    resp_missing = await client.post(
        f"/accounts/{missing_id}/entries",
        headers={"Idempotency-Key": "k1"},
        json={"entry_type": "CREDIT", "amount_cents": 100},
    )
    assert resp_missing.status_code == 404

    account_id = await _create_account(client)

    no_header = await client.post(
        f"/accounts/{account_id}/entries",
        json={"entry_type": "CREDIT", "amount_cents": 100},
    )
    assert no_header.status_code == 422

    blank_header = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "   "},
        json={"entry_type": "CREDIT", "amount_cents": 100},
    )
    assert blank_header.status_code == 422

    zero_amount = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "k-zero"},
        json={"entry_type": "CREDIT", "amount_cents": 0},
    )
    assert zero_amount.status_code == 422

    float_amount = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "k-float"},
        json={"entry_type": "CREDIT", "amount_cents": 10.0},
    )
    assert float_amount.status_code == 422

    bool_amount = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "k-bool"},
        json={"entry_type": "CREDIT", "amount_cents": True},
    )
    assert bool_amount.status_code == 422


async def test_list_entries_paginated(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    resp_missing = await client.get(f"/accounts/{missing_id}/entries")
    assert resp_missing.status_code == 404

    account_id = await _create_account(client, "Extrato")

    empty_resp = await client.get(f"/accounts/{account_id}/entries")
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}

    for i in range(5):
        resp = await client.post(
            f"/accounts/{account_id}/entries",
            headers={"Idempotency-Key": f"ext-{i}"},
            json={"entry_type": "CREDIT", "amount_cents": (i + 1) * 100},
        )
        assert resp.status_code == 201

    page_1 = await client.get(f"/accounts/{account_id}/entries", params={"limit": 2, "offset": 0})
    assert page_1.status_code == 200
    data_1 = page_1.json()
    assert data_1["total"] == 5
    assert data_1["limit"] == 2
    assert data_1["offset"] == 0
    assert len(data_1["items"]) == 2
    assert [item["amount_cents"] for item in data_1["items"]] == [500, 400]

    page_2 = await client.get(f"/accounts/{account_id}/entries", params={"limit": 2, "offset": 2})
    assert page_2.status_code == 200
    assert [item["amount_cents"] for item in page_2.json()["items"]] == [300, 200]

    bad_limit = await client.get(f"/accounts/{account_id}/entries", params={"limit": 0})
    assert bad_limit.status_code == 422
