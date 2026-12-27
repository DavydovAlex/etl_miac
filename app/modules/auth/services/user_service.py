from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.modules.auth.enums import SystemRole
from app.modules.auth.models import Role, User

class UserServiceError(ValueError):
    pass

def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)).all())

def create_user(
    db: Session,
    username: str,
    full_name: str,
    password: str,
    role_ids: list[int],
) -> User:
    clean_username = username.strip()
    if db.scalar(select(User).where(User.username == clean_username)):
        raise UserServiceError("Пользователь с таким логином уже существует")

    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))).all()) if role_ids else []
    user = User(
        username=clean_username,
        full_name=full_name.strip(),
        hashed_password=hash_password(password),
        roles=roles,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

def update_user(
    db: Session,
    user_id: int,
    actor_id: int,
    full_name: str,
    new_password: str,
    role_ids: list[int],
) -> User:
    target = db.get(User, user_id)
    if not target:
        raise UserServiceError("Пользователь не найден")

    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))).all()) if role_ids else []
    if target.id == actor_id and not any(r.code == SystemRole.ADMIN for r in roles):
        raise UserServiceError("Нельзя снять роль администратора с самого себя")

    target.full_name = full_name.strip() or target.username
    target.roles = roles
    if new_password.strip():
        target.hashed_password = hash_password(new_password.strip())

    db.commit()
    return target

def toggle_user_active(db: Session, user_id: int, actor_id: int) -> None:
    target = db.get(User, user_id)
    if not target or target.id == actor_id:
        raise UserServiceError("Нельзя заблокировать самого себя")

    target.is_active = not target.is_active
    if not target.is_active:
        target.sessions.clear()

    db.commit()

def delete_user(db: Session, user_id: int, actor_id: int) -> None:
    target = db.get(User, user_id)
    if not target:
        raise UserServiceError("Пользователь не найден")
    if target.id == actor_id:
        raise UserServiceError("Нельзя удалить самого себя")

    db.delete(target)
    db.commit()