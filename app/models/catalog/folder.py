from typing import TYPE_CHECKING

from sqlalchemy import Column, ForeignKey, Integer, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BaseModel

if TYPE_CHECKING:
    from app.models.auth.role import Role
    from app.models.pipelines.pipeline import Pipeline

folder_roles = Table(
    "folder_roles",
    Base.metadata,
    Column("folder_id", Integer, ForeignKey("folders.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)

class Folder(BaseModel):
    __tablename__ = "folders"

    name: Mapped[str] = mapped_column(String(150))
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("folders.id", ondelete="CASCADE"), nullable=True, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped["Folder | None"] = relationship(
        remote_side="Folder.id", back_populates="children"
    )
    children: Mapped[list["Folder"]] = relationship(
        back_populates="parent",
        cascade="all, delete-orphan",
        order_by="Folder.sort_order, Folder.name",
    )
    roles: Mapped[list["Role"]] = relationship(secondary=folder_roles, lazy="selectin")
    pipelines: Mapped[list["Pipeline"]] = relationship(
        back_populates="folder",
        order_by="Pipeline.title",
        cascade="all, delete-orphan",
    )