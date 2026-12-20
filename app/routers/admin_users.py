from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.database import DbSession
from app.dependencies import AdminUser
from app.enums import SystemRole
from app.models.auth import Role, User
from app.security import hash_password

router = APIRouter(prefix="/admin/users", tags=["admin-users"])
templates = Jinja2Templates(directory="app/templates")

@router.get("", response_class=HTMLResponse)
def users_and_roles_page(
    request: Request,
    db: DbSession,
    current_user: AdminUser,
):
    users = db.scalars(select(User).order_by(User.id)).all()
    roles = db.scalars(select(Role).order_by(Role.id)).all()
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        {
            "user": current_user,
            "users": users,
            "roles": roles,
            "system_roles": set(SystemRole),
        },
    )

@router.post("/create")
def create_user(
    db: DbSession,
    current_user: AdminUser,
    username: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    role_ids: list[int] = Form(default=[]),
):
    clean_username = username.strip()
    if db.scalar(select(User).where(User.username == clean_username)):
        raise HTTPException(status_code=400, detail="Пользователь с таким логином уже существует")

    roles = db.scalars(select(Role).where(Role.id.in_(role_ids))).all() if role_ids else []
    new_user = User(
        username=clean_username,
        full_name=full_name.strip(),
        hashed_password=hash_password(password),
        roles=list(roles),
    )
    db.add(new_user)
    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/update")
def update_user(
    user_id: int,
    db: DbSession,
    current_user: AdminUser,
    full_name: str = Form(...),
    new_password: str = Form(default=""),
    role_ids: list[int] = Form(default=[]),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))).all()) if role_ids else []

    if target.id == current_user.id and not any(r.code == SystemRole.ADMIN for r in roles):
        raise HTTPException(status_code=400, detail="Нельзя снять роль администратора с самого себя")

    target.full_name = full_name.strip() or target.username
    target.roles = roles
    if new_password.strip():
        target.hashed_password = hash_password(new_password.strip())

    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/toggle-active")
def toggle_user_active(
    user_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    target = db.get(User, user_id)
    if not target or target.id == current_user.id:
        raise HTTPException(status_code=400, detail="Нельзя заблокировать самого себя")

    target.is_active = not target.is_active
    if not target.is_active:
        target.sessions.clear()

    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/delete")
def delete_user(
    user_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if target.id == current_user.id:
        raise HTTPException(status_code=400, detail="Нельзя удалить самого себя")

    db.delete(target)
    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/roles/create")
def create_role(
    db: DbSession,
    current_user: AdminUser,
    code: str = Form(...),
    name: str = Form(...),
    description: str = Form(default=""),
):
    clean_code = code.strip().lower().replace(" ", "_")
    if not clean_code:
        raise HTTPException(status_code=400, detail="Код роли не может быть пустым")
    if db.scalar(select(Role).where(Role.code == clean_code)):
        raise HTTPException(status_code=400, detail="Роль с таким кодом уже существует")

    role = Role(
        code=clean_code,
        name=name.strip(),
        description=description.strip() or None,
    )
    db.add(role)
    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/roles/{role_id}/delete")
def delete_role(
    role_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    role = db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    if role.code in SystemRole:
        raise HTTPException(status_code=400, detail="Системную роль удалить нельзя")

    db.delete(role)
    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)