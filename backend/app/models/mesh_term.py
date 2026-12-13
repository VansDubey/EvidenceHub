from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class MeshTerm(Base):
    __tablename__ = "mesh_terms"
    __table_args__ = (
        UniqueConstraint("descriptor_ui", name="uq_mesh_terms_descriptor_ui"),
        CheckConstraint(
            "length(trim(descriptor_ui)) > 0",
            name="ck_mesh_terms_descriptor_ui_nonempty",
        ),
        CheckConstraint(
            "length(trim(term)) > 0",
            name="ck_mesh_terms_term_nonempty",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    descriptor_ui: Mapped[str] = mapped_column(String(20), nullable=False)
    term: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
