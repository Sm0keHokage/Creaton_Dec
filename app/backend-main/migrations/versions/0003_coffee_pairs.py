"""Кофе-встречи: отметка о вопросе «Встреча состоялась?»

Revision ID: 0003_coffee_pairs
Revises: 0002_recognition_coffee
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_coffee_pairs"
down_revision = "0002_recognition_coffee"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("coffee_pair", sa.Column("met_asked_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("coffee_pair", "met_asked_at")
