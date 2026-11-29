import uuid


class LedgerDomainError(Exception):
    """Base exception for domain errors in the ledger service layer."""


class AccountNotFoundError(LedgerDomainError):
    def __init__(self, account_id: uuid.UUID) -> None:
        self.account_id = account_id
        super().__init__(f"Account {account_id} not found")


class InsufficientFundsError(LedgerDomainError):
    def __init__(
        self,
        account_id: uuid.UUID,
        available_cents: int,
        requested_cents: int,
    ) -> None:
        self.account_id = account_id
        self.available_cents = available_cents
        self.requested_cents = requested_cents
        super().__init__(
            f"Insufficient funds for account {account_id}: "
            f"available={available_cents} cents, requested={requested_cents} cents"
        )


class IdempotencyConflictError(LedgerDomainError):
    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__(
            f"Idempotency-Key '{idempotency_key}' was already used with a different payload"
        )
