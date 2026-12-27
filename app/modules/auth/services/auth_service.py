from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import generate_session_token, hash_password, verify_password
from app.modules.auth.enums import SystemRole
from app.modules.auth.models import Role, User, UserSession

class AuthError(ValueError):
    pass

def login_or_register(db: Session, username: str, password: str) -> str:
    clean_username = username.strip()
    user = db.scalar(select(User).where(User.username == clean_username))

    if user is None:
        if len(clean_username) < 3 or len(password) < 6:
            raise AuthError("Для регистрации нового пользователя логин должен быть от 3 символов, а пароль — от 6")

        default_role = db.scalar(select(Role).where(Role.code == SystemRole.USER))
        user = User(
            username=clean_username,
            full_name=clean_username,
            hashed_password=hash_password(password),
            roles=[default_role] if default_role else [],
        )
        db.add(user)
        db.flush()
    else:
        if not user.is_active or not verify_password(password, user.hashed_password):
            raise AuthError("Неверный логин, пароль или учетная запись отключена")

    token = generate_session_token()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.SESSION_EXPIRE_HOURS)
    db.add(UserSession(token=token, user_id=user.id, expires_at=expires_at))
    db.commit()
    return token

def logout_session(db: Session, token: str | None) -> None:
    if not token:
        return
    session = db.get(UserSession, token)
    if session:
        db.delete(session)
        db.commit()

