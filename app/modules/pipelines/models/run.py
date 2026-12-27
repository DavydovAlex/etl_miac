from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel
from app.modules.pipelines.enums import RunStatus

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.pipelines.models.pipeline import Pipeline, PipelineVersion

class PipelineRun(BaseModel):
    __tablename__ = "pipeline_runs"

    pipeline_id: Mapped[int] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    pipeline_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("pipeline_versions.id", ondelete="SET NULL"), nullable=True
    )
    started_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[str] = mapped_column(String(30), default=RunStatus.PENDING, index=True)
    params_values: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    pipeline: Mapped["Pipeline"] = relationship(back_populates="runs", lazy="joined")
    version: Mapped["PipelineVersion | None"] = relationship(lazy="joined")
    started_by: Mapped["User | None"] = relationship(lazy="joined")