import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.accounts import AccountCreate, AccountListResponse, AccountResponse
from app.services.account_service import AccountService

router = APIRouter(prefix="/accounts", tags=["accounts"])


def get_account_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AccountService:
    return AccountService(session)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=AccountResponse)
async def create_account(
    payload: AccountCreate,
    service: Annotated[AccountService, Depends(get_account_service)],
) -> AccountResponse:
    account = await service.create_account(payload)
    return AccountResponse.model_validate(account)


@router.get("", response_model=AccountListResponse)
async def list_accounts(
    service: Annotated[AccountService, Depends(get_account_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AccountListResponse:
    items, total = await service.list_accounts(limit=limit, offset=offset)
    return AccountListResponse(
        items=[AccountResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{account_id}", response_model=AccountResponse)
async def get_account(
    account_id: uuid.UUID,
    service: Annotated[AccountService, Depends(get_account_service)],
) -> AccountResponse:
    account = await service.get_account(account_id)
    return AccountResponse.model_validate(account)
