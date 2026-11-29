import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.db.models import EntryType
from app.schemas.common import ensure_utc

MAX_BIGINT = 9_223_372_036_854_775_807


class EntryCreate(BaseModel):
    entry_type: EntryType
    amount_cents: Annotated[StrictInt, Field(gt=0, le=MAX_BIGINT)]
    description: str | None = Field(default=None, max_length=255)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped if stripped else None


class EntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    entry_type: EntryType
    amount_cents: int
    idempotency_key: str
    reverses_entry_id: uuid.UUID | None
    description: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_created_at(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class BalanceResponse(BaseModel):
    account_id: uuid.UUID
    balance_cents: int
    as_of: datetime

    @field_validator("as_of")
    @classmethod
    def normalize_as_of(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class EntryListResponse(BaseModel):
    items: list[EntryResponse]
    total: int
    limit: int
    offset: int
