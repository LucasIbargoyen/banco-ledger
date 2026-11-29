import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Account
from app.db.retry import run_with_db_retry
from app.repositories.account_repository import AccountRepository
from app.schemas.accounts import AccountCreate
from app.services.exceptions import AccountNotFoundError


class AccountService:
    """Business operations for customer accounts."""

    def __init__(
        self,
        session: AsyncSession,
        account_repo: AccountRepository | None = None,
    ) -> None:
        self._session = session
        self._account_repo = account_repo or AccountRepository()

    async def create_account(self, payload: AccountCreate) -> Account:
        async def _op() -> Account:
            async with self._session.begin():
                return await self._account_repo.create(self._session, payload.customer_name)

        return await run_with_db_retry(_op)

    async def get_account(self, account_id: uuid.UUID) -> Account:
        async def _op() -> Account:
            async with self._session.begin():
                account = await self._account_repo.get_by_id(self._session, account_id)
                if account is None:
                    raise AccountNotFoundError(account_id)
                return account

        return await run_with_db_retry(_op)

    async def list_accounts(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Account], int]:
        async def _op() -> tuple[list[Account], int]:
            async with self._session.begin():
                return await self._account_repo.list_all(
                    self._session,
                    limit=limit,
                    offset=offset,
                )

        return await run_with_db_retry(_op)
