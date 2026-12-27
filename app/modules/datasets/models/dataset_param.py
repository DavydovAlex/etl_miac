from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel
from app.modules.datasets.enums import ParamType

if TYPE_CHECKING:
    from app.modules.datasets.models.dataset import DatasetVersion

class DatasetParam(BaseModel):
    __tablename__ = "dataset_params"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="CASCADE"), index=True
    )
    param_name: Mapped[str] = mapped_column(String(100))
    param_type: Mapped[str] = mapped_column(String(30), default=ParamType.TEXT)
    default_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    version: Mapped["DatasetVersion"] = relationship(back_populates="params")