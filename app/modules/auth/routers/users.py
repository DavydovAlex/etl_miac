from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission, SystemRole
from app.modules.auth.services import role_service, user_service

router = APIRouter(
    prefix="/admin/users",
    tags=["admin-users"],
    dependencies=[Depends(require_perm(SystemPermission.USER_MANAGE))],
)

@router.get("", response_class=HTMLResponse)
def users_and_roles_page(request: Request, db: DbSession, current_user: CurrentUser):
    return templates.TemplateResponse(
        request,
        "auth/users.html",
        {
            "user": current_user,
            "users": user_service.list_users(db),
            "roles": role_service.list_roles(db),
            "grouped_permissions": role_service.get_grouped_permissions(db),
            "system_roles": set(SystemRole),
        },
    )

@router.post("/create")
def create_user(
    db: DbSession,
    username: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    role_ids: list[int] = Form(default=[]),
):
    try:
        user_service.create_user(db, username, full_name, password, role_ids)
    except user_service.UserServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/update")
def update_user(
    user_id: int,
    db: DbSession,
    current_user: CurrentUser,
    full_name: str = Form(...),
    new_password: str = Form(default=""),
    role_ids: list[int] = Form(default=[]),
):
    try:
        user_service.update_user(db, user_id, current_user.id, full_name, new_password, role_ids)
    except user_service.UserServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/toggle-active")
def toggle_user_active(user_id: int, db: DbSession, current_user: CurrentUser):
    try:
        user_service.toggle_user_active(db, user_id, current_user.id)
    except user_service.UserServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{user_id}/delete")
def delete_user(user_id: int, db: DbSession, current_user: CurrentUser):
    try:
        user_service.delete_user(db, user_id, current_user.id)
    except user_service.UserServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)