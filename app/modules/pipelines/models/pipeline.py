from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.folders.models import Folder
    from app.modules.pipelines.models.export import PipelineExport
    from app.modules.pipelines.models.run import PipelineRun
    from app.modules.pipelines.models.step import PipelineStep

class Pipeline(BaseModel):
    __tablename__ = "pipelines"

    code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    folder_id: Mapped[int | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    active_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("pipeline_versions.id", use_alter=True, ondelete="SET NULL"),
        nullable=True,
    )

    folder: Mapped["Folder | None"] = relationship(lazy="joined")
    versions: Mapped[list["PipelineVersion"]] = relationship(
        back_populates="pipeline",
        foreign_keys="PipelineVersion.pipeline_id",
        order_by="PipelineVersion.version_num.desc()",
        cascade="all, delete-orphan",
    )
    active_version: Mapped["PipelineVersion | None"] = relationship(
        foreign_keys=[active_version_id],
        post_update=True,
        lazy="joined",
    )
    runs: Mapped[list["PipelineRun"]] = relationship(
        back_populates="pipeline",
        order_by="PipelineRun.id.desc()",
        cascade="all, delete-orphan",
    )

class PipelineVersion(BaseModel):
    __tablename__ = "pipeline_versions"

    pipeline_id: Mapped[int] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    version_num: Mapped[int] = mapped_column(Integer, default=1)
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    pipeline: Mapped["Pipeline"] = relationship(
        back_populates="versions", foreign_keys=[pipeline_id]
    )
    created_by: Mapped["User | None"] = relationship(lazy="joined")
    steps: Mapped[list["PipelineStep"]] = relationship(
        back_populates="version",
        order_by="PipelineStep.step_order",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    exports: Mapped[list["PipelineExport"]] = relationship(
        back_populates="version",
        order_by="PipelineExport.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )