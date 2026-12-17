"""ORM model for singleton application settings (app_settings)."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AppSetting(Base):
    """Singleton row (id = 1) holding exporter profile and outreach guardrails."""

    __tablename__ = "app_settings"
    __table_args__ = (CheckConstraint("id = 1", name="singleton_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    exporter_name: Mapped[str] = mapped_column(
        String(200), nullable=False, server_default=text("''")
    )
    exporting_country: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'India'")
    )
    default_target_country: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'United States'")
    )
    default_product_name: Mapped[str] = mapped_column(
        String(150), nullable=False, server_default=text("'Singing Bowls'")
    )
    default_product_description: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    daily_send_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("100")
    )
    send_delay_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("10")
    )
    smtp_check_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
