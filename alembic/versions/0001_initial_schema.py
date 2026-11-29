"""Schema inicial: contas e lançamentos do ledger.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("customer_name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "entry_type",
            sa.Enum("CREDIT", "DEBIT", name="entry_type"),
            nullable=False,
        ),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(80), nullable=False),
        sa.Column(
            "reverses_entry_id",
            sa.Uuid(),
            sa.ForeignKey("ledger_entries.id"),
            nullable=True,
        ),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents > 0", name="ck_entry_amount_positive"),
        sa.UniqueConstraint("account_id", "idempotency_key", name="uq_entry_idempotency"),
    )
    op.create_index("ix_entry_account_created", "ledger_entries", ["account_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_entry_account_created", table_name="ledger_entries")
    op.drop_table("ledger_entries")
    op.drop_table("accounts")
    sa.Enum(name="entry_type").drop(op.get_bind(), checkfirst=True)
