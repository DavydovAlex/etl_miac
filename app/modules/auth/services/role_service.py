from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.modules.auth.enums import DEFAULT_PERMISSIONS_META, DEFAULT_ROLES_META, SystemRole
from app.modules.auth.models import Permission, Role, User

class RoleServiceError(ValueError):
    pass

def list_roles(db: Session) -> list[Role]:
    return list(db.scalars(select(Role).order_by(Role.id)).all())

def get_grouped_permissions(db: Session) -> dict[str, list[Permission]]:
    perms = db.scalars(select(Permission).order_by(Permission.group_name, Permission.id)).all()
    grouped: dict[str, list[Permission]] = defaultdict(list)
    for perm in perms:
        grouped[perm.group_name].append(perm)
    return dict(grouped)

def create_role(
    db: Session,
    code: str,
    name: str,
    description: str,
    permission_ids: list[int],
) -> Role:
    clean_code = code.strip().lower().replace(" ", "_")
    if not clean_code:
        raise RoleServiceError("Код роли не может быть пустым")
    if db.scalar(select(Role).where(Role.code == clean_code)):
        raise RoleServiceError("Роль с таким кодом уже существует")

    perms = list(db.scalars(select(Permission).where(Permission.id.in_(permission_ids))).all()) if permission_ids else []
    role = Role(
        code=clean_code,
        name=name.strip(),
        description=description.strip() or None,
        permissions=perms,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    return role

def update_role(
    db: Session,
    role_id: int,
    name: str,
    description: str,
    permission_ids: list[int],
) -> Role:
    role = db.get(Role, role_id)
    if not role:
        raise RoleServiceError("Роль не найдена")

    role.name = name.strip() or role.name
    role.description = description.strip() or None

    if role.code != SystemRole.ADMIN:
        perms = list(db.scalars(select(Permission).where(Permission.id.in_(permission_ids))).all()) if permission_ids else []
        role.permissions = perms

    db.commit()
    return role

def delete_role(db: Session, role_id: int) -> None:
    role = db.get(Role, role_id)
    if not role:
        raise RoleServiceError("Роль не найдена")
    if role.code in SystemRole:
        raise RoleServiceError("Системную роль удалить нельзя")

    db.delete(role)
    db.commit()

def sync_default_rbac(db: Session) -> None:
    roles_by_code = {r.code: r for r in db.scalars(select(Role)).all()}
    for role_code, (name, desc) in DEFAULT_ROLES_META.items():
        if role_code not in roles_by_code:
            role = Role(code=role_code, name=name, description=desc)
            db.add(role)
            roles_by_code[role_code] = role
    db.flush()

    perms_by_code = {p.code: p for p in db.scalars(select(Permission)).all()}
    for perm_code, (name, group_name, default_roles) in DEFAULT_PERMISSIONS_META.items():
        if perm_code not in perms_by_code:
            perm = Permission(code=perm_code, name=name, group_name=group_name)
            for role_code in default_roles:
                if role_code in roles_by_code:
                    perm.roles.append(roles_by_code[role_code])
            db.add(perm)
        else:
            perm = perms_by_code[perm_code]
            perm.name = name
            perm.group_name = group_name

    if not db.scalar(select(User).where(User.username == settings.INITIAL_ADMIN_USER)):
        admin_role = roles_by_code.get(SystemRole.ADMIN)
        db.add(
            User(
                username=settings.INITIAL_ADMIN_USER,
                full_name="Системный администратор",
                hashed_password=hash_password(settings.INITIAL_ADMIN_PASSWORD),
                roles=[admin_role] if admin_role else [],
            )
        )

    db.commit()