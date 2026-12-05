"""Версия 2 (признание) и версия 3 (кофе-встречи)

Revision ID: 0002_recognition_coffee
Revises: 0001_initial
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_recognition_coffee"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())
TS = sa.DateTime(timezone=True)


def created(name: str = "created_at") -> sa.Column:
    return sa.Column(name, TS, server_default=sa.text("now()"), nullable=False)


def fk(column: str, table: str, ref: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{ref}.id"], name=f"fk_{table}_{column}_{ref}", ondelete=ondelete
    )


def upgrade() -> None:
    # --- кофе-встречи ---
    op.create_table(
        "coffee_profile",
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("frequency", sa.String(16), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("interests", JSONB, nullable=False),
        sa.Column("paused_until", sa.Date()),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("priority", sa.Boolean(), nullable=False),
        created("updated_at"),
        fk("employee_id", "coffee_profile", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("employee_id", name="pk_coffee_profile"),
    )
    op.create_table(
        "coffee_pair",
        sa.Column("id", sa.Integer()),
        sa.Column("period", sa.String(16), nullable=False),
        sa.Column("employee_a", sa.Integer(), nullable=False),
        sa.Column("employee_b", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("meeting_at", TS),
        sa.Column("proposed_by", sa.Integer()),
        sa.Column("met_a", sa.Boolean()),
        sa.Column("met_b", sa.Boolean()),
        created(),
        created("updated_at"),
        fk("employee_a", "coffee_pair", "employee", "CASCADE"),
        fk("employee_b", "coffee_pair", "employee", "CASCADE"),
        fk("proposed_by", "coffee_pair", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_coffee_pair"),
    )
    op.create_index("ix_coffee_pair_status", "coffee_pair", ["status"])
    op.create_index("ix_coffee_pair_a", "coffee_pair", ["employee_a", "created_at"])
    op.create_index("ix_coffee_pair_b", "coffee_pair", ["employee_b", "created_at"])
    op.create_table(
        "coffee_message",
        sa.Column("id", sa.Integer()),
        sa.Column("pair_id", sa.Integer(), nullable=False),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        created(),
        fk("pair_id", "coffee_message", "coffee_pair", "CASCADE"),
        fk("sender_id", "coffee_message", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_coffee_message"),
    )
    op.create_index("ix_coffee_message_pair_id", "coffee_message", ["pair_id"])
    op.create_table(
        "coffee_complaint",
        sa.Column("id", sa.Integer()),
        sa.Column("pair_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        created(),
        fk("pair_id", "coffee_complaint", "coffee_pair", "CASCADE"),
        fk("author_id", "coffee_complaint", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_coffee_complaint"),
    )
    op.create_index("ix_coffee_complaint_pair_id", "coffee_complaint", ["pair_id"])

    # --- признание ---
    op.create_table(
        "thanks",
        sa.Column("id", sa.Integer()),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("recipient_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("ticket_id", sa.Integer()),
        sa.Column("coffee_pair_id", sa.Integer()),
        sa.Column("quarter", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("flags", JSONB, nullable=False),
        sa.Column("hr_comment", sa.Text()),
        sa.Column("decided_by", sa.Integer()),
        sa.Column("decided_at", TS),
        sa.Column("released_at", TS),
        sa.Column("contribution_missing", sa.Boolean(), nullable=False),
        sa.Column("clarification_requested", sa.Boolean(), nullable=False),
        sa.Column("excluded_from_leaders", sa.Boolean(), nullable=False),
        created(),
        created("updated_at"),
        fk("sender_id", "thanks", "employee", "CASCADE"),
        fk("recipient_id", "thanks", "employee", "CASCADE"),
        fk("ticket_id", "thanks", "ticket", "SET NULL"),
        fk("coffee_pair_id", "thanks", "coffee_pair", "SET NULL"),
        fk("decided_by", "thanks", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_thanks"),
    )
    op.create_index("ix_thanks_quarter", "thanks", ["quarter"])
    op.create_index("ix_thanks_status", "thanks", ["status"])
    op.create_index("ix_thanks_sender_quarter", "thanks", ["sender_id", "quarter"])
    op.create_index("ix_thanks_recipient_quarter", "thanks", ["recipient_id", "quarter"])
    op.create_index(
        "ix_thanks_text_trgm",
        "thanks",
        ["text"],
        postgresql_using="gin",
        postgresql_ops={"text": "gin_trgm_ops"},
    )

    op.create_table(
        "grain_ledger",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("ref_id", sa.Integer()),
        sa.Column("author_id", sa.Integer()),
        created(),
        fk("employee_id", "grain_ledger", "employee", "CASCADE"),
        fk("author_id", "grain_ledger", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_grain_ledger"),
    )
    op.create_index("ix_grain_ledger_employee_id", "grain_ledger", ["employee_id"])
    op.create_index(
        "uq_grain_ledger_thanks",
        "grain_ledger",
        ["ref_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'thanks'"),
    )

    op.create_table(
        "merch_item",
        sa.Column("id", sa.Integer()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("sizes", JSONB, nullable=False),
        sa.Column("stock", sa.Integer(), nullable=False),
        sa.Column("image_url", sa.String(512)),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_merch_item"),
        sa.UniqueConstraint("code", name="uq_merch_item_code"),
    )
    op.create_table(
        "merch_order",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("size", sa.String(16)),
        sa.Column("site", sa.String(128), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        created(),
        created("updated_at"),
        fk("employee_id", "merch_order", "employee", "CASCADE"),
        fk("item_id", "merch_order", "merch_item", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_merch_order"),
    )
    op.create_index("ix_merch_order_employee_id", "merch_order", ["employee_id"])
    op.create_index("ix_merch_order_status", "merch_order", ["status"])

    op.create_table(
        "leader_nomination",
        sa.Column("id", sa.Integer()),
        sa.Column("quarter", sa.String(8), nullable=False),
        sa.Column("manager_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("approver_id", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("decided_at", TS),
        created(),
        fk("manager_id", "leader_nomination", "employee", "CASCADE"),
        fk("employee_id", "leader_nomination", "employee", "CASCADE"),
        fk("approver_id", "leader_nomination", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_leader_nomination"),
    )
    op.create_index("ix_leader_nomination_quarter", "leader_nomination", ["quarter"])
    op.create_index("ix_leader_nomination_manager_id", "leader_nomination", ["manager_id"])
    op.create_index("ix_leader_nomination_approver_id", "leader_nomination", ["approver_id"])

    op.create_table(
        "leader_status",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("period", sa.String(8), nullable=False),
        sa.Column("approved_by", sa.Integer()),
        created(),
        fk("employee_id", "leader_status", "employee", "CASCADE"),
        fk("approved_by", "leader_status", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_leader_status"),
        sa.UniqueConstraint("employee_id", "kind", "period", name="uq_leader_status_employee_id"),
    )
    op.create_index("ix_leader_status_employee_id", "leader_status", ["employee_id"])


def downgrade() -> None:
    for table in (
        "leader_status",
        "leader_nomination",
        "merch_order",
        "merch_item",
        "grain_ledger",
        "thanks",
        "coffee_complaint",
        "coffee_message",
        "coffee_pair",
        "coffee_profile",
    ):
        op.drop_table(table)
