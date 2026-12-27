from datetime import datetime, timezone
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status

from app.core.database import DbSession
from app.modules.auth.enums import SystemPermission, SystemRole
from app.modules.auth.models import User, UserSession


class NotAuthenticatedException(Exception):
    pass


def get_current_user(
    db: DbSession,
    session_token: str | None = Cookie(default=None, alias="etl_session"),
) -> User:
    if not session_token:
        raise NotAuthenticatedException()

    user_session = db.get(UserSession, session_token)
    if user_session is None or user_session.expires_at < datetime.now(timezone.utc):
        if user_session:
            db.delete(user_session)
            db.commit()
        raise NotAuthenticatedException()

    user = user_session.user
    if user is None or not user.is_active:
        raise NotAuthenticatedException()

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_perm(*required_perms: SystemPermission | str):
    """Проверяет, что у пользователя есть хотя бы одно из указанных прав (админ проходит всегда)."""

    def checker(user: CurrentUser) -> User:
        if any(user.has_perm(perm) for perm in required_perms):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав для выполнения действия",
        )

    return checker


def require_role(role_code: str):
    def checker(user: CurrentUser) -> User:
        if not user.has_role(role_code) and not user.is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Недостаточно прав для выполнения действия",
            )
        return user

    return checker


require_admin = require_role(SystemRole.ADMIN)
AdminUser = Annotated[User, Depends(require_admin)]