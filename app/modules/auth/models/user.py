from functools import cached_property
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.modules.auth.enums import SystemRole
from app.modules.auth.models.role import user_roles
from app.core.database import BaseModel

if TYPE_CHECKING:
    from app.modules.auth.models.role import Role
    from app.modules.auth.models.session import UserSession


class User(BaseModel):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    roles: Mapped[list["Role"]] = relationship(
        secondary=user_roles,
        back_populates="users",
        lazy="selectin",
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    def has_role(self, role_code: str) -> bool:
        return any(r.code == role_code for r in self.roles)

    @property
    def is_admin(self) -> bool:
        return self.has_role(SystemRole.ADMIN)

    @cached_property
    def permission_codes(self) -> set[str]:
        return {perm.code for role in self.roles for perm in role.permissions}

    def has_perm(self, perm_code: str) -> bool:
        if self.is_admin:
            return True
        return perm_code in self.permission_codes
