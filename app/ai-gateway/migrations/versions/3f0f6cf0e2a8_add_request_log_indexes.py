"""add request log indexes

Revision ID: 3f0f6cf0e2a8
Revises: 0051e5872a9e
Create Date: 2026-05-14 11:20:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = "3f0f6cf0e2a8"
down_revision: Union[str, Sequence[str], None] = "0051e5872a9e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_request_log_created_at",
        "request_log",
        ["created_at"],
    )
    op.create_index(
        "ix_request_log_provider",
        "request_log",
        ["provider"],
    )
    op.create_index(
        "ix_request_log_source",
        "request_log",
        ["source"],
    )
    op.create_index(
        "ix_request_log_success",
        "request_log",
        ["success"],
    )
    op.create_index(
        "ix_request_log_prompt_id",
        "request_log",
        ["prompt_id"],
    )
    op.create_index(
        "ix_request_log_provider_created_at",
        "request_log",
        ["provider", "created_at"],
    )
    op.create_index(
        "ix_request_log_source_created_at",
        "request_log",
        ["source", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_request_log_source_created_at", table_name="request_log")
    op.drop_index("ix_request_log_provider_created_at", table_name="request_log")
    op.drop_index("ix_request_log_prompt_id", table_name="request_log")
    op.drop_index("ix_request_log_success", table_name="request_log")
    op.drop_index("ix_request_log_source", table_name="request_log")
    op.drop_index("ix_request_log_provider", table_name="request_log")
    op.drop_index("ix_request_log_created_at", table_name="request_log")
