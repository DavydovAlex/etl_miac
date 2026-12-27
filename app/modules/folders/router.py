from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.folders.enums import FOLDER_SCOPE_LABELS, FolderScope
from app.modules.folders.services import folder_service
from app.modules.pipelines.services import pipeline_service

router = APIRouter(tags=["folders"])
FolderManager = Depends(require_perm(SystemPermission.FOLDER_MANAGE))

@router.get("/folders/{folder_id}/content", response_class=HTMLResponse)
def folder_content_partial(
    folder_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
):
    try:
        folder = folder_service.get_folder(db, folder_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    pipelines = (
        pipeline_service.list_pipelines(db, folder_id=folder_id)
        if folder.scope == FolderScope.PIPELINES
        else []
    )

    return templates.TemplateResponse(
        request,
        "folders/_folder_content.html",
        {"user": user, "folder": folder, "pipelines": pipelines},
    )

# --- Администрирование папок ---

@router.get("/admin/folders", response_class=HTMLResponse, dependencies=[FolderManager])
def admin_folders_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    scope: FolderScope = FolderScope.PIPELINES,
):
    all_folders = folder_service.list_folders(db, scope=scope)
    tree = folder_service.build_folder_tree(all_folders)

    return templates.TemplateResponse(
        request,
        "folders/admin.html",
        {
            "user": current_user,
            "current_scope": scope,
            "scope_labels": FOLDER_SCOPE_LABELS,
            "all_folders": all_folders,
            "tree": tree,
            "folder_options": folder_service.flatten_tree_options(tree),
        },
    )

@router.post("/admin/folders/create", dependencies=[FolderManager])
def create_folder(
    db: DbSession,
    name: str = Form(...),
    scope: FolderScope = Form(default=FolderScope.PIPELINES),
    parent_id: str = Form(default=""),
    sort_order: int = Form(default=0),
):
    parsed_parent_id = int(parent_id) if parent_id.strip() else None
    try:
        folder_service.create_folder(db, name, scope, parsed_parent_id, sort_order)
    except folder_service.FolderServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/admin/folders?scope={scope.value}", status_code=303)

@router.post("/admin/folders/{folder_id}/delete", dependencies=[FolderManager])
def delete_folder(folder_id: int, db: DbSession):
    try:
        folder_service.delete_folder(db, folder_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/admin/folders", status_code=303)