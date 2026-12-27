from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse

from app.core.database import DbSession
from app.modules.auth.dependencies import require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.auth.services import role_service

router = APIRouter(
    prefix="/admin/users/roles",
    tags=["admin-roles"],
    dependencies=[Depends(require_perm(SystemPermission.USER_MANAGE))],
)

@router.post("/create")
def create_role(
    db: DbSession,
    code: str = Form(...),
    name: str = Form(...),
    description: str = Form(default=""),
    permission_ids: list[int] = Form(default=[]),
):
    try:
        role_service.create_role(db, code, name, description, permission_ids)
    except role_service.RoleServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{role_id}/update")
def update_role(
    role_id: int,
    db: DbSession,
    name: str = Form(...),
    description: str = Form(default=""),
    permission_ids: list[int] = Form(default=[]),
):
    try:
        role_service.update_role(db, role_id, name, description, permission_ids)
    except role_service.RoleServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)

@router.post("/{role_id}/delete")
def delete_role(role_id: int, db: DbSession):
    try:
        role_service.delete_role(db, role_id)
    except role_service.RoleServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url="/admin/users", status_code=303)