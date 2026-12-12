"""database-backed catalogs and live outage news tables

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27 23:59:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_services",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("label", sa.String(150), nullable=False),
        sa.Column("keywords", sa.JSON(), nullable=False),
        sa.Column("title_terms", sa.JSON(), nullable=False),
        sa.Column("news_query", sa.String(300), nullable=False),
        sa.Column("status_kind", sa.String(40), nullable=True),
        sa.Column("status_url", sa.String(500), nullable=True),
        sa.Column("default_categories", sa.JSON(), nullable=False),
        sa.Column("show_on_dashboard", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_status", sa.String(40), nullable=True),
        sa.Column("last_summary", sa.Text(), nullable=True),
        sa.Column("official_summary", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_external_services_key", "external_services", ["key"], unique=True)

    op.create_table(
        "external_outage_news",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("service_id", sa.Integer(), sa.ForeignKey("external_services.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("source", sa.String(150), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_external_outage_news_service_id", "external_outage_news", ["service_id"])

    op.create_table(
        "classification_intents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("ticket_categories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(150), nullable=False),
        sa.Column("patterns", sa.JSON(), nullable=False),
        sa.Column("priority_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_classification_intents_name", "classification_intents", ["name"], unique=True)
    op.create_index("ix_classification_intents_category_id", "classification_intents", ["category_id"])

    op.create_table(
        "chat_prompts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("prompt_text", sa.Text(), nullable=False),
        sa.Column("quick_replies", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_chat_prompts_kind", "chat_prompts", ["kind"])
    op.create_index("ix_chat_prompts_key", "chat_prompts", ["key"])

    op.create_table(
        "monitored_endpoints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("label", sa.String(150), nullable=False),
        sa.Column("probe_type", sa.String(20), nullable=False),
        sa.Column("host", sa.String(255), nullable=True),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_monitored_endpoints_name", "monitored_endpoints", ["name"], unique=True)


def downgrade() -> None:
    op.drop_table("monitored_endpoints")
    op.drop_table("chat_prompts")
    op.drop_table("classification_intents")
    op.drop_table("external_outage_news")
    op.drop_table("external_services")
