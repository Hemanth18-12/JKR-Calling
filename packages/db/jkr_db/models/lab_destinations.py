from datetime import datetime
from uuid import UUID

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from jkr_db.base import Base, TenantMixin


class LabDestination(Base, TenantMixin):
    __tablename__ = "test_destinations"
    __table_args__ = (UniqueConstraint("workspace_id", "phone"),)

    phone: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(12))
    requester: Mapped[UUID]
    digest: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    verified_at: Mapped[datetime | None]
