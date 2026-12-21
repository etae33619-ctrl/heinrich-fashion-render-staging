from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.catalog.models import new_id
from app.db.base import Base


class StaffAccount(Base):
    __tablename__ = "staff_accounts"
    __table_args__ = (
        UniqueConstraint("email_normalized", name="uq_staff_accounts_email_normalized"),
        CheckConstraint("role IN ('owner', 'manager')", name="ck_staff_accounts_role"),
        CheckConstraint("status IN ('active', 'invited', 'deactivated')", name="ck_staff_accounts_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email_normalized: Mapped[str] = mapped_column(String(254), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    totp_secret_ciphertext: Mapped[str | None] = mapped_column(String(512))
    totp_enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    totp_last_counter: Mapped[int] = mapped_column(Integer, nullable=False, default=-1)
    failed_attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class StaffSession(Base):
    __tablename__ = "staff_sessions"
    __table_args__ = (CheckConstraint("state IN ('pending_factor', 'active')", name="ck_staff_sessions_state"),)
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    factor_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
