"""Журнал Помощника (ИИ-13): подробности ответа ассистента в search_log

Revision ID: 0004_assistant_journal
Revises: 0003_coffee_pairs
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_assistant_journal"
down_revision = "0003_coffee_pairs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "search_log",
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("search_log", "details")
