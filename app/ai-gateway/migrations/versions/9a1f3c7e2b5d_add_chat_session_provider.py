"""add provider column to chat_session

Revision ID: 9a1f3c7e2b5d
Revises: 51fd74b4aa23
Create Date: 2026-09-15 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9a1f3c7e2b5d"
down_revision: Union[str, Sequence[str], None] = "51fd74b4aa23"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chat_session",
        sa.Column("provider", sa.String(length=50), nullable=False, server_default="local_rag"),
    )


def downgrade() -> None:
    op.drop_column("chat_session", "provider")
