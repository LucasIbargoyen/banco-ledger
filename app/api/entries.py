import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.entries import BalanceResponse, EntryCreate, EntryListResponse, EntryResponse
from app.services.entry_service import EntryService

router = APIRouter(prefix="/accounts/{account_id}", tags=["entries"])


def get_entry_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> EntryService:
    return EntryService(session)


def parse_idempotency_key(
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=80)],
) -> str:
    stripped = idempotency_key.strip()
    if not stripped:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Idempotency-Key header cannot be blank",
        )
    return stripped


@router.post("/entries", status_code=status.HTTP_201_CREATED, response_model=EntryResponse)
async def create_entry(
    account_id: uuid.UUID,
    payload: EntryCreate,
    idempotency_key: Annotated[str, Depends(parse_idempotency_key)],
    service: Annotated[EntryService, Depends(get_entry_service)],
    response: Response,
) -> EntryResponse:
    entry, created = await service.create_entry(account_id, idempotency_key, payload)
    if not created:
        response.status_code = status.HTTP_200_OK
    return EntryResponse.model_validate(entry)


@router.get("/entries", response_model=EntryListResponse)
async def list_entries(
    account_id: uuid.UUID,
    service: Annotated[EntryService, Depends(get_entry_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EntryListResponse:
    items, total = await service.list_entries(account_id, limit=limit, offset=offset)
    return EntryListResponse(
        items=[EntryResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/balance", response_model=BalanceResponse)
async def get_balance(
    account_id: uuid.UUID,
    service: Annotated[EntryService, Depends(get_entry_service)],
    at: Annotated[
        datetime | None,
        Query(description="Instante ISO 8601 para consulta histórica (ex.: 2026-11-28T16:00:00Z)"),
    ] = None,
) -> BalanceResponse:
    balance_cents, as_of = await service.get_balance(account_id, at=at)
    return BalanceResponse(
        account_id=account_id,
        balance_cents=balance_cents,
        as_of=as_of,
    )
