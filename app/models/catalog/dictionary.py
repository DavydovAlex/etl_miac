from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel

if TYPE_CHECKING:
    from app.models.auth.user import User

class Dictionary(BaseModel):
    __tablename__ = "dictionaries"

    code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    active_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("dictionary_versions.id", use_alter=True, ondelete="SET NULL"),
        nullable=True,
    )

    versions: Mapped[list["DictionaryVersion"]] = relationship(
        back_populates="dictionary",
        foreign_keys="DictionaryVersion.dictionary_id",
        order_by="DictionaryVersion.version_num.desc()",
        cascade="all, delete-orphan",
    )
    active_version: Mapped["DictionaryVersion | None"] = relationship(
        foreign_keys=[active_version_id],
        post_update=True,
        lazy="joined",
    )

class DictionaryVersion(BaseModel):
    __tablename__ = "dictionary_versions"

    dictionary_id: Mapped[int] = mapped_column(
        ForeignKey("dictionaries.id", ondelete="CASCADE"), index=True
    )
    version_num: Mapped[int] = mapped_column(Integer)
    file_path: Mapped[str] = mapped_column(String(500))  # относительный путь в STORAGE_ROOT
    columns_meta: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    dictionary: Mapped["Dictionary"] = relationship(
        back_populates="versions", foreign_keys=[dictionary_id]
    )
    created_by: Mapped["User | None"] = relationship(lazy="joined")