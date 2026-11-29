import uuid

from httpx import AsyncClient


async def test_create_and_get_account(client: AsyncClient) -> None:
    create_resp = await client.post("/accounts", json={"customer_name": "  Maria Silva  "})
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["customer_name"] == "Maria Silva"
    assert uuid.UUID(created["id"])
    assert "created_at" in created

    get_resp = await client.get(f"/accounts/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json() == created


async def test_create_account_rejects_blank_name(client: AsyncClient) -> None:
    resp = await client.post("/accounts", json={"customer_name": "   "})
    assert resp.status_code == 422


async def test_get_account_not_found(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    resp = await client.get(f"/accounts/{missing_id}")
    assert resp.status_code == 404
    assert str(missing_id) in resp.json()["detail"]
