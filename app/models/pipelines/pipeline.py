from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Boolean
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel

if TYPE_CHECKING:
    from app.models.auth.user import User
    from app.models.catalog.folder import Folder
    from app.models.sources.data_source import DataSource

class Pipeline(BaseModel):
    __tablename__ = "pipelines"

    code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    folder_id: Mapped[int] = mapped_column(
        ForeignKey("folders.id", ondelete="CASCADE"), index=True
    )
    active_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("pipeline_versions.id", use_alter=True, ondelete="SET NULL"),
        nullable=True,
    )

    folder: Mapped["Folder"] = relationship(back_populates="pipelines", lazy="joined")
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
    version_num: Mapped[int] = mapped_column(Integer)

    # Входные параметры формы запуска:
    # [{"name": "date_from", "label": "Дата с", "type": "date", "required": true}, ...]
    input_params: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    pipeline: Mapped["Pipeline"] = relationship(
        back_populates="versions", foreign_keys=[pipeline_id]
    )
    steps: Mapped[list["PipelineStep"]] = relationship(
        back_populates="version",
        order_by="PipelineStep.step_order",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    created_by: Mapped["User | None"] = relationship(lazy="joined")
    exports: Mapped[list["PipelineExport"]] = relationship(
        back_populates="version",
        order_by="PipelineExport.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

class PipelineStep(BaseModel):
    __tablename__ = "pipeline_steps"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_versions.id", ondelete="CASCADE"), index=True
    )
    step_order: Mapped[int] = mapped_column(Integer)           # 1, 2, 3...
    step_type: Mapped[str] = mapped_column(String(30))         # "source" | "sql"
    alias: Mapped[str] = mapped_column(String(100))            # имя таблицы в схеме run_{id} (например, t_payments)

    # Для step_type == "source" (запрещаем удаление источника, если он используется в шаге)
    data_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=True
    )

    # Для step_type == "sql"
    sql_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Дополнительные настройки шага (например, маппинг параметров запуска в параметры источника)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    version: Mapped["PipelineVersion"] = relationship(back_populates="steps")
    data_source: Mapped["DataSource | None"] = relationship(lazy="joined")
    bindings: Mapped[list["PipelineStepBinding"]] = relationship(
        back_populates="step",
        order_by="PipelineStepBinding.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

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

    # pending | running | done | failed
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    params_values: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    pipeline: Mapped["Pipeline"] = relationship(back_populates="runs", lazy="joined")
    version: Mapped["PipelineVersion | None"] = relationship(lazy="joined")
    started_by: Mapped["User | None"] = relationship(lazy="joined")


class PipelineExport(BaseModel):
    __tablename__ = "pipeline_exports"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_versions.id", ondelete="CASCADE"), index=True
    )
    source_alias: Mapped[str] = mapped_column(String(100))               # из какой таблицы run_{id} брать данные
    file_format: Mapped[str] = mapped_column(String(20), default="xlsx") # xlsx | csv | parquet
    filename_template: Mapped[str] = mapped_column(String(200), default="report")
    sheet_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    version: Mapped["PipelineVersion"] = relationship(back_populates="exports")


class PipelineStepBinding(BaseModel):
    __tablename__ = "pipeline_step_bindings"

    step_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_steps.id", ondelete="CASCADE"), index=True
    )
    # Имя bind-переменной в SQL текущего шага (например, date_from или inn)
    param_name: Mapped[str] = mapped_column(String(100))

    # Режим получения значения: manual | from_step_param | from_step_rows
    source_mode: Mapped[str] = mapped_column(String(30), default="manual")

    # Для source_mode == "manual"
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    param_type: Mapped[str] = mapped_column(String(30), default="text")  # date | text | number
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)

    # Для source_mode == "from_step_param" (например, step_order=1, param_name="date_from")
    ref_step_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ref_param_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Для source_mode == "from_step_rows" (алиас таблицы предыдущего шага и имя колонки)
    ref_table_alias: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ref_column_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    step: Mapped["PipelineStep"] = relationship(back_populates="bindings")