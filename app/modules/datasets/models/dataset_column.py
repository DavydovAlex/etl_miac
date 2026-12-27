from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel
from app.modules.datasets.enums import ColumnDataType

if TYPE_CHECKING:
    from app.modules.datasets.models.dataset import DatasetVersion

class DatasetColumn(BaseModel):
    __tablename__ = "dataset_columns"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(100))
    source_column_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    column_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_type: Mapped[str] = mapped_column(String(30), default=ColumnDataType.STRING)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    version: Mapped["DatasetVersion"] = relationship(back_populates="columns")