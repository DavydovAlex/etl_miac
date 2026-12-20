from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.auth.role import user_roles
from app.models.base import BaseModel

from app.enums import SystemRole

if TYPE_CHECKING:
    from app.models.auth.role import Role
    from app.models.auth.session import UserSession


class User(BaseModel):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    roles: Mapped[list["Role"]] = relationship(
        secondary=user_roles, back_populates="users", lazy="selectin"
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    def has_role(self, role_code: str) -> bool:
        return any(r.code == role_code for r in self.roles)

    @property
    def is_admin(self) -> bool:
        return self.has_role(SystemRole.ADMIN)
