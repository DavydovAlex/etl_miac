from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import BaseModel

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.datasets.models.dataset_column import DatasetColumn
    from app.modules.datasets.models.dataset_param import DatasetParam
    from app.modules.datasets.models.db_connection import DbConnection
    from app.modules.folders.models import Folder

class Dataset(BaseModel):
    __tablename__ = "datasets"

    code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # DatasetKind

    folder_id: Mapped[int | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    active_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )

    folder: Mapped["Folder | None"] = relationship()
    active_version: Mapped["DatasetVersion | None"] = relationship(
        foreign_keys=[active_version_id], post_update=True, lazy="joined"
    )
    versions: Mapped[list["DatasetVersion"]] = relationship(
        back_populates="dataset",
        foreign_keys="DatasetVersion.dataset_id",
        order_by="DatasetVersion.version_num.desc()",
        cascade="all, delete-orphan",
    )

class DatasetVersion(BaseModel):
    __tablename__ = "dataset_versions"

    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    version_num: Mapped[int] = mapped_column(Integer, default=1)
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # 1. Настройки для kind == 'db_query'
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("db_connections.id", ondelete="SET NULL"), nullable=True
    )
    sql_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    split_column: Mapped[str | None] = mapped_column(String(100), nullable=True)
    chunk_size: Mapped[int] = mapped_column(Integer, default=50000)

    # 2. Настройки для kind == 'dictionary' и 'file_upload'
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sheet_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    csv_delimiter: Mapped[str] = mapped_column(String(5), default=";")
    allowed_extensions: Mapped[str | None] = mapped_column(String(100), nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 3. Настройки для kind == 'python' (Selenium / BaseCollector)
    handler_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    dataset: Mapped["Dataset"] = relationship(
        back_populates="versions", foreign_keys=[dataset_id]
    )
    connection: Mapped["DbConnection | None"] = relationship(lazy="joined")
    created_by: Mapped["User | None"] = relationship(lazy="joined")
    columns: Mapped[list["DatasetColumn"]] = relationship(
        back_populates="version",
        order_by="DatasetColumn.sort_order, DatasetColumn.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    params: Mapped[list["DatasetParam"]] = relationship(
        back_populates="version",
        order_by="DatasetParam.sort_order, DatasetParam.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )