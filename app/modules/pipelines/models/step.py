from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel
from app.modules.datasets.enums import ParamType
from app.modules.pipelines.enums import BindingSourceMode, StepType

if TYPE_CHECKING:
    from app.modules.datasets.models import Dataset, DatasetVersion
    from app.modules.pipelines.models.pipeline import PipelineVersion

class PipelineStep(BaseModel):
    __tablename__ = "pipeline_steps"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_versions.id", ondelete="CASCADE"), index=True
    )
    step_order: Mapped[int] = mapped_column(Integer)
    step_type: Mapped[str] = mapped_column(String(30), default=StepType.DATASET)
    alias: Mapped[str] = mapped_column(String(100))

    # Для step_type == "dataset" (запрещаем удаление используемого датасета)
    dataset_id: Mapped[int | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT"), nullable=True
    )
    # Если None — берется dataset.active_version; если указано — фиксированная версия
    dataset_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"), nullable=True
    )

    # Для step_type == "sql"
    sql_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Для step_type == "python" (имя трансформера и его параметры)
    handler_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    version: Mapped["PipelineVersion"] = relationship(back_populates="steps")
    dataset: Mapped["Dataset | None"] = relationship(lazy="joined")
    dataset_version: Mapped["DatasetVersion | None"] = relationship(lazy="joined")
    inputs: Mapped[list["StepInput"]] = relationship(
        back_populates="step",
        order_by="StepInput.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

class StepInput(BaseModel):
    __tablename__ = "pipeline_step_inputs"

    step_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_steps.id", ondelete="CASCADE"), index=True
    )
    param_name: Mapped[str] = mapped_column(String(100))
    source_mode: Mapped[str] = mapped_column(String(30), default=BindingSourceMode.MANUAL)

    # Для source_mode == "manual"
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    param_type: Mapped[str] = mapped_column(String(30), default=ParamType.TEXT)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)

    # Для source_mode == "from_step_param"
    ref_step_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ref_param_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Для source_mode == "from_step_rows"
    ref_table_alias: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ref_column_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    step: Mapped["PipelineStep"] = relationship(back_populates="inputs")