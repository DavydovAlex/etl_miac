from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel
from app.modules.pipelines.enums import ExportFormat

if TYPE_CHECKING:
    from app.modules.pipelines.models.pipeline import PipelineVersion

class PipelineExport(BaseModel):
    __tablename__ = "pipeline_exports"

    version_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_versions.id", ondelete="CASCADE"), index=True
    )
    source_alias: Mapped[str] = mapped_column(String(100))
    file_format: Mapped[str] = mapped_column(String(20), default=ExportFormat.XLSX)
    filename_template: Mapped[str] = mapped_column(String(200), default="report")
    sheet_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Настройки нарезки и формата CSV
    max_rows_per_file: Mapped[int | None] = mapped_column(Integer, nullable=True)
    csv_delimiter: Mapped[str] = mapped_column(String(10), default=";")

    version: Mapped["PipelineVersion"] = relationship(back_populates="exports")