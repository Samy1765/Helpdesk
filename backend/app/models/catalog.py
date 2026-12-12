"""
Precision AI - Database-backed application catalogs and live outage cache:
  * ExternalService & ExternalOutageNews (monitored cloud platforms + fetched outage news)
  * ClassificationIntent (intent detection regex rules & labels)
  * ChatPrompt (starter prompts, symptom questions, scope question)
  * MonitoredEndpoint (internal service health probe targets)
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base, JSONType, utcnow


class ExternalService(Base):
    __tablename__ = "external_services"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSONType, default=list)
    title_terms: Mapped[list[str]] = mapped_column(JSONType, default=list)
    news_query: Mapped[str] = mapped_column(String(300), nullable=False)
    status_kind: Mapped[Optional[str]] = mapped_column(String(40))
    status_url: Mapped[Optional[str]] = mapped_column(String(500))
    default_categories: Mapped[list[str]] = mapped_column(JSONType, default=list)
    show_on_dashboard: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_status: Mapped[Optional[str]] = mapped_column(String(40))
    last_summary: Mapped[Optional[str]] = mapped_column(Text)
    official_summary: Mapped[Optional[str]] = mapped_column(Text)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    news_items: Mapped[list["ExternalOutageNews"]] = relationship(
        back_populates="service", cascade="all, delete-orphan", lazy="selectin"
    )


class ExternalOutageNews(Base):
    __tablename__ = "external_outage_news"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(
        ForeignKey("external_services.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    service: Mapped["ExternalService"] = relationship(back_populates="news_items")


class ClassificationIntent(Base):
    __tablename__ = "classification_intents"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("ticket_categories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    patterns: Mapped[list[str]] = mapped_column(JSONType, default=list)
    priority_order: Mapped[int] = mapped_column(Integer, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    category = relationship("TicketCategory", lazy="joined")


class ChatPrompt(Base):
    __tablename__ = "chat_prompts"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    quick_replies: Mapped[list[str]] = mapped_column(JSONType, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class MonitoredEndpoint(Base):
    __tablename__ = "monitored_endpoints"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    probe_type: Mapped[str] = mapped_column(String(20), nullable=False)
    host: Mapped[Optional[str]] = mapped_column(String(255))
    port: Mapped[Optional[int]] = mapped_column(Integer)
    url: Mapped[Optional[str]] = mapped_column(String(500))
    categories: Mapped[list[str]] = mapped_column(JSONType, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class AllowedDomain(Base):
    __tablename__ = "allowed_domains"

    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    organization_name: Mapped[Optional[str]] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
