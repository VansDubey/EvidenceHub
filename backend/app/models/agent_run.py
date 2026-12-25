from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_agent_runs_run_id"),
        CheckConstraint("length(trim(run_id)) > 0", name="ck_agent_runs_run_id_nonempty"),
        CheckConstraint("length(trim(topic)) > 0", name="ck_agent_runs_topic_nonempty"),
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'timed_out', 'step_limit_reached')",
            name="ck_agent_runs_status",
        ),
        CheckConstraint("step_count >= 0", name="ck_agent_runs_step_count_nonneg"),
        Index("ix_agent_runs_user_created_at", "user_id", "created_at"),
        Index("ix_agent_runs_topic", "topic"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default="completed",
    )
    tool_calls_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    final_recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    step_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
