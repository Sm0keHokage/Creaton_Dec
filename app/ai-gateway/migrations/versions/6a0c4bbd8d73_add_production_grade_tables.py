"""add production grade tables

Revision ID: 6a0c4bbd8d73
Revises: 3f0f6cf0e2a8
Create Date: 2026-05-14 12:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "6a0c4bbd8d73"
down_revision: Union[str, Sequence[str], None] = "3f0f6cf0e2a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "api_key",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("owner", sa.String(length=255), nullable=True),
        sa.Column("source", sa.String(length=255), nullable=True),
        sa.Column("key_hash", sa.String(length=128), nullable=False),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )
    op.create_index("ix_api_key_key_hash", "api_key", ["key_hash"])
    op.create_index("ix_api_key_source", "api_key", ["source"])

    op.create_table(
        "prompt_version",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("prompt_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("variables", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["prompt_id"], ["prompt.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("prompt_id", "version", name="uq_prompt_version_number"),
    )
    op.create_index("ix_prompt_version_prompt_id", "prompt_version", ["prompt_id"])
    op.create_index("ix_prompt_version_status", "prompt_version", ["status"])

    op.create_table(
        "model_pricing",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("input_per_1k_usd", sa.Numeric(18, 8), nullable=False),
        sa.Column("output_per_1k_usd", sa.Numeric(18, 8), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider", "model", name="uq_model_pricing_provider_model"),
    )
    op.create_index("ix_model_pricing_provider_model", "model_pricing", ["provider", "model"])

    op.create_table(
        "admin_audit_log",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=True),
        sa.Column("entity_id", sa.String(length=255), nullable=True),
        sa.Column("ip_address", sa.String(length=100), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_admin_audit_log_created_at", "admin_audit_log", ["created_at"])
    op.create_index("ix_admin_audit_log_action", "admin_audit_log", ["action"])

    op.add_column("request_log", sa.Column("prompt_version_id", sa.UUID(), nullable=True))
    op.add_column("request_log", sa.Column("api_key_id", sa.UUID(), nullable=True))
    op.add_column("request_log", sa.Column("estimated_cost_usd", sa.Numeric(18, 8), nullable=True))
    op.create_foreign_key(
        "fk_request_log_prompt_version_id",
        "request_log",
        "prompt_version",
        ["prompt_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_request_log_api_key_id",
        "request_log",
        "api_key",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_request_log_api_key_id", "request_log", ["api_key_id"])
    op.create_index("ix_request_log_prompt_version_id", "request_log", ["prompt_version_id"])


def downgrade() -> None:
    op.drop_index("ix_request_log_prompt_version_id", table_name="request_log")
    op.drop_index("ix_request_log_api_key_id", table_name="request_log")
    op.drop_constraint("fk_request_log_api_key_id", "request_log", type_="foreignkey")
    op.drop_constraint("fk_request_log_prompt_version_id", "request_log", type_="foreignkey")
    op.drop_column("request_log", "estimated_cost_usd")
    op.drop_column("request_log", "api_key_id")
    op.drop_column("request_log", "prompt_version_id")

    op.drop_index("ix_admin_audit_log_action", table_name="admin_audit_log")
    op.drop_index("ix_admin_audit_log_created_at", table_name="admin_audit_log")
    op.drop_table("admin_audit_log")

    op.drop_index("ix_model_pricing_provider_model", table_name="model_pricing")
    op.drop_table("model_pricing")

    op.drop_index("ix_prompt_version_status", table_name="prompt_version")
    op.drop_index("ix_prompt_version_prompt_id", table_name="prompt_version")
    op.drop_table("prompt_version")

    op.drop_index("ix_api_key_source", table_name="api_key")
    op.drop_index("ix_api_key_key_hash", table_name="api_key")
    op.drop_table("api_key")
