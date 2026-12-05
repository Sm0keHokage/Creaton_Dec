"""Начальная схема: версия 1 (MVP)

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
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
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "department",
        sa.Column("id", sa.Integer()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("parent_id", sa.Integer()),
        sa.Column("business_unit", sa.String(64), nullable=False),
        sa.Column("is_finance_function", sa.Boolean(), nullable=False),
        fk("parent_id", "department", "department", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_department"),
        sa.UniqueConstraint("code", name="uq_department_code"),
    )

    op.create_table(
        "employee",
        sa.Column("id", sa.Integer()),
        sa.Column("ad_login", sa.String(128), nullable=False),
        sa.Column("fio", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255)),
        sa.Column("phone", sa.String(64)),
        sa.Column("position", sa.String(255)),
        sa.Column("department_id", sa.Integer()),
        sa.Column("manager_id", sa.Integer()),
        sa.Column("business_unit", sa.String(64), nullable=False),
        sa.Column("site", sa.String(128)),
        sa.Column("hire_date", sa.Date()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        fk("department_id", "employee", "department", "SET NULL"),
        fk("manager_id", "employee", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_employee"),
        sa.UniqueConstraint("ad_login", name="uq_employee_ad_login"),
    )

    op.create_table(
        "role_assignment",
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        fk("employee_id", "role_assignment", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("employee_id", "role", name="pk_role_assignment"),
    )

    op.create_table(
        "user_settings",
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("hide_from_feed", sa.Boolean(), nullable=False),
        sa.Column("onboarding_done", sa.Boolean(), nullable=False),
        sa.Column("hidden_cards", JSONB, nullable=False),
        sa.Column("notification_prefs", JSONB, nullable=False),
        created("updated_at"),
        fk("employee_id", "user_settings", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("employee_id", name="pk_user_settings"),
    )

    op.create_table(
        "category",
        sa.Column("id", sa.Integer()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("icon", sa.String(64)),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_category"),
        sa.UniqueConstraint("code", name="uq_category_code"),
    )

    op.create_table(
        "service",
        sa.Column("id", sa.Integer()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("sla_days", sa.Integer(), nullable=False),
        sa.Column("synonyms", JSONB, nullable=False),
        sa.Column("keywords", JSONB, nullable=False),
        sa.Column("examples", JSONB, nullable=False),
        sa.Column("form_schema", JSONB, nullable=False),
        sa.Column("is_finance", sa.Boolean(), nullable=False),
        sa.Column("business_units", JSONB),
        sa.Column("external_url", sa.String(512)),
        sa.Column("itilium_service_code", sa.String(128)),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        created(),
        created("updated_at"),
        fk("category_id", "service", "category", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_service"),
        sa.UniqueConstraint("code", name="uq_service_code"),
    )
    op.create_index("ix_service_category_id", "service", ["category_id"])
    op.create_index(
        "ix_service_name_trgm",
        "service",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )

    op.create_table(
        "service_legacy_map",
        sa.Column("id", sa.Integer()),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("old_service_code", sa.String(512), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("requests_year", sa.Integer(), nullable=False),
        fk("service_id", "service_legacy_map", "service", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_service_legacy_map"),
        sa.UniqueConstraint("source", "old_service_code", name="uq_service_legacy_map_source"),
    )
    op.create_index("ix_service_legacy_map_service_id", "service_legacy_map", ["service_id"])

    op.create_table(
        "service_stats",
        sa.Column("id", sa.Integer()),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("department_id", sa.Integer()),
        sa.Column("imported_requests", sa.Integer(), nullable=False),
        sa.Column("requests_year", sa.Integer(), nullable=False),
        sa.Column("popularity", sa.Float(), nullable=False),
        created("updated_at"),
        fk("service_id", "service_stats", "service", "CASCADE"),
        fk("department_id", "service_stats", "department", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_service_stats"),
    )
    op.create_index(
        "uq_service_stats_company",
        "service_stats",
        ["service_id"],
        unique=True,
        postgresql_where=sa.text("department_id IS NULL"),
    )
    op.create_index(
        "uq_service_stats_department",
        "service_stats",
        ["service_id", "department_id"],
        unique=True,
        postgresql_where=sa.text("department_id IS NOT NULL"),
    )

    op.create_table(
        "synonym",
        sa.Column("id", sa.Integer()),
        sa.Column("term", sa.String(255), nullable=False),
        sa.Column("service_id", sa.Integer()),
        sa.Column("needs_clarification", sa.Boolean(), nullable=False),
        sa.Column("clarification_options", JSONB, nullable=False),
        fk("service_id", "synonym", "service", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_synonym"),
        sa.UniqueConstraint("term", "service_id", name="uq_synonym_term"),
    )
    op.create_index("ix_synonym_term", "synonym", ["term"])

    op.create_table(
        "search_log",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer()),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("normalized_query", sa.Text(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("results", JSONB, nullable=False),
        sa.Column("chosen_service_id", sa.Integer()),
        sa.Column("is_empty", sa.Boolean(), nullable=False),
        sa.Column("used_fallback", sa.Boolean(), nullable=False),
        sa.Column("ended_with_ticket", sa.Boolean(), nullable=False),
        created(),
        fk("employee_id", "search_log", "employee", "SET NULL"),
        fk("chosen_service_id", "search_log", "service", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_search_log"),
    )
    op.create_index("ix_search_log_employee_id", "search_log", ["employee_id"])
    op.create_index("ix_search_log_created_at", "search_log", ["created_at"])

    op.create_table(
        "ticket",
        sa.Column("id", sa.Integer()),
        sa.Column("itilium_id", sa.String(64)),
        sa.Column("number", sa.String(32)),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Integer()),
        sa.Column("suggested_category_id", sa.Integer()),
        sa.Column("category_id", sa.Integer()),
        sa.Column("final_category_id", sa.Integer()),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("fields", JSONB, nullable=False),
        sa.Column("query_text", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("urgency", sa.String(16), nullable=False),
        sa.Column("is_free_form", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("search_log_id", sa.Integer()),
        sa.Column("repeat_of_id", sa.Integer()),
        sa.Column("executor_id", sa.Integer()),
        sa.Column("executor_name", sa.String(255)),
        sa.Column("due_at", TS),
        created(),
        created("updated_at"),
        sa.Column("closed_at", TS),
        sa.Column("rating", sa.Integer()),
        fk("employee_id", "ticket", "employee", "CASCADE"),
        fk("service_id", "ticket", "service", "SET NULL"),
        fk("suggested_category_id", "ticket", "category", "SET NULL"),
        fk("category_id", "ticket", "category", "SET NULL"),
        fk("final_category_id", "ticket", "category", "SET NULL"),
        fk("search_log_id", "ticket", "search_log", "SET NULL"),
        fk("repeat_of_id", "ticket", "ticket", "SET NULL"),
        fk("executor_id", "ticket", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_ticket"),
        sa.UniqueConstraint("itilium_id", name="uq_ticket_itilium_id"),
    )
    op.create_index("ix_ticket_number", "ticket", ["number"])
    op.create_index("ix_ticket_service_id", "ticket", ["service_id"])
    op.create_index("ix_ticket_created_at", "ticket", ["created_at"])
    op.create_index("ix_ticket_employee_created", "ticket", ["employee_id", "created_at"])

    op.create_table(
        "ticket_status_history",
        sa.Column("id", sa.Integer()),
        sa.Column("ticket_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("author", sa.String(255)),
        created(),
        fk("ticket_id", "ticket_status_history", "ticket", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_ticket_status_history"),
    )
    op.create_index("ix_ticket_status_history_ticket_id", "ticket_status_history", ["ticket_id"])

    op.create_table(
        "attachment",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("ticket_id", sa.Integer()),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("storage_path", sa.String(512), nullable=False),
        created(),
        fk("employee_id", "attachment", "employee", "CASCADE"),
        fk("ticket_id", "attachment", "ticket", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_attachment"),
    )
    op.create_index("ix_attachment_employee_id", "attachment", ["employee_id"])
    op.create_index("ix_attachment_ticket_id", "attachment", ["ticket_id"])

    op.create_table(
        "favorite",
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        created(),
        fk("employee_id", "favorite", "employee", "CASCADE"),
        fk("service_id", "favorite", "service", "CASCADE"),
        sa.PrimaryKeyConstraint("employee_id", "service_id", name="pk_favorite"),
    )

    op.create_table(
        "bot_node",
        sa.Column("id", sa.Integer()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("parent_id", sa.Integer()),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("answer", sa.Text()),
        sa.Column("actions", JSONB, nullable=False),
        sa.Column("keywords", JSONB, nullable=False),
        sa.Column("is_quick", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        fk("parent_id", "bot_node", "bot_node", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_bot_node"),
        sa.UniqueConstraint("code", name="uq_bot_node_code"),
    )

    op.create_table(
        "bot_event",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer()),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        created(),
        fk("employee_id", "bot_event", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_bot_event"),
    )
    op.create_index("ix_bot_event_employee_id", "bot_event", ["employee_id"])
    op.create_index("ix_bot_event_type", "bot_event", ["type"])
    op.create_index("ix_bot_event_created_at", "bot_event", ["created_at"])

    op.create_table(
        "notification",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        created(),
        fk("employee_id", "notification", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_notification"),
    )
    op.create_index("ix_notification_employee_created", "notification", ["employee_id", "created_at"])

    op.create_table(
        "push_subscription",
        sa.Column("id", sa.Integer()),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.String(255), nullable=False),
        sa.Column("auth", sa.String(255), nullable=False),
        sa.Column("user_agent", sa.String(512)),
        created(),
        fk("employee_id", "push_subscription", "employee", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_push_subscription"),
        sa.UniqueConstraint("endpoint", name="uq_push_subscription_endpoint"),
    )
    op.create_index("ix_push_subscription_employee_id", "push_subscription", ["employee_id"])

    op.create_table(
        "news",
        sa.Column("id", sa.Integer()),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("site", sa.String(128)),
        sa.Column("url", sa.String(512)),
        created("published_at"),
        sa.PrimaryKeyConstraint("id", name="pk_news"),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer()),
        sa.Column("actor_id", sa.Integer()),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64)),
        sa.Column("data", JSONB, nullable=False),
        created(),
        fk("actor_id", "audit_log", "employee", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
    )

    op.create_table(
        "itilium_stub_ticket",
        sa.Column("id", sa.Integer()),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("executor_login", sa.String(128)),
        sa.Column("executor_name", sa.String(255)),
        sa.Column("category_code", sa.String(64)),
        sa.Column("comments", JSONB, nullable=False),
        sa.Column("auto_progress", sa.Boolean(), nullable=False),
        sa.Column("due_at", TS),
        created(),
        created("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_itilium_stub_ticket"),
        sa.UniqueConstraint("number", name="uq_itilium_stub_ticket_number"),
    )
    op.create_index("ix_itilium_stub_ticket_updated_at", "itilium_stub_ticket", ["updated_at"])


def downgrade() -> None:
    for table in (
        "itilium_stub_ticket",
        "audit_log",
        "news",
        "push_subscription",
        "notification",
        "bot_event",
        "bot_node",
        "favorite",
        "attachment",
        "ticket_status_history",
        "ticket",
        "search_log",
        "synonym",
        "service_stats",
        "service_legacy_map",
        "service",
        "category",
        "user_settings",
        "role_assignment",
        "employee",
        "department",
    ):
        op.drop_table(table)
