from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, String, Text, Boolean, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel

if TYPE_CHECKING:
    from app.models.sources.connection import DbConnection
    from app.models.catalog.dictionary import Dictionary, DictionaryVersion

class DataSource(BaseModel):
    __tablename__ = "data_sources"

    code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(40), index=True)  # SourceType (обработчик)

    # Привязка к конкретному серверу БД (для source_type == 'db_query')
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("db_connections.id", ondelete="SET NULL"), nullable=True
    )
    sql_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Привязка к справочнику (для source_type == 'dictionary')
    dictionary_id: Mapped[int | None] = mapped_column(
        ForeignKey("dictionaries.id", ondelete="SET NULL"), nullable=True
    )
    fixed_dictionary_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("dictionary_versions.id", ondelete="SET NULL"), nullable=True
    )

    # Специфичные настройки обработчика в JSONB:
    # - db_query: {"split_column": "CREATED_DATE", "chunk_size": 50000}
    # - file_upload: {"required_columns": ["inn", "amount"], "allowed_ext": [".xlsx", ".csv"]}
    # - selenium: {"scraper_name": "registry_parser", "default_params": {}}
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    connection: Mapped["DbConnection | None"] = relationship(lazy="joined")
    dictionary: Mapped["Dictionary | None"] = relationship(lazy="joined")
    fixed_version: Mapped["DictionaryVersion | None"] = relationship(lazy="joined")
    fields: Mapped[list["DataSourceField"]] = relationship(
        back_populates="data_source",
        order_by="DataSourceField.sort_order, DataSourceField.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    params: Mapped[list["DataSourceParam"]] = relationship(
        back_populates="data_source",
        order_by="DataSourceParam.sort_order, DataSourceParam.id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class DataSourceField(BaseModel):
    __tablename__ = "data_source_fields"

    data_source_id: Mapped[int] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(100))
    source_column_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    column_index: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1, 2, 3... (если не нашли по имени)
    data_type: Mapped[str] = mapped_column(String(30), default="string")  # FieldDataType
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    data_source: Mapped["DataSource"] = relationship(back_populates="fields")

class DataSourceParam(BaseModel):
    __tablename__ = "data_source_params"

    data_source_id: Mapped[int] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    param_name: Mapped[str] = mapped_column(String(100))                  # имя переменной без двоеточия (date_from)
    param_type: Mapped[str] = mapped_column(String(30), default="text")     # date | text | number
    default_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    data_source: Mapped["DataSource"] = relationship(back_populates="params")