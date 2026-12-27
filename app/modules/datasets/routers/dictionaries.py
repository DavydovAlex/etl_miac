import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.datasets.services import dataset_service, dictionary_service
from app.modules.folders.enums import FolderScope
from app.modules.folders.services import folder_service

router = APIRouter(prefix="/dictionaries", tags=["dictionaries"])
ViewDicts = Depends(require_perm(SystemPermission.DICT_VIEW))
ManageDicts = Depends(require_perm(SystemPermission.DICT_MANAGE))

@router.get("", response_class=HTMLResponse, dependencies=[ViewDicts])
def dictionaries_list_page(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    folder_id: int | None = None,
):
    tree = folder_service.get_tree(db, scope=FolderScope.DICTIONARIES)
    return templates.TemplateResponse(
        request,
        "datasets/dictionaries_list.html",
        {
            "user": user,
            "dictionaries": dictionary_service.list_dictionaries(db, folder_id=folder_id),
            "tree": tree,
            "folder_options": folder_service.flatten_tree_options(tree),
            "selected_folder_id": folder_id,
            "can_edit": user.has_perm(SystemPermission.DICT_MANAGE),
        },
    )

@router.post("/create", dependencies=[ManageDicts])
async def create_dictionary(
    db: DbSession,
    user: CurrentUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: str = Form(default=""),
    mode: str = Form(default="file"),
    file: UploadFile | None = File(default=None),
    grid_json: str = Form(default=""),
    comment: str = Form(default="Первоначальная загрузка"),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    try:
        dictionary = dictionary_service.create_dictionary_shell(
            db, code, title, description, folder_id=parsed_folder_id
        )
        if mode == "file":
            if not file or not file.filename:
                raise dictionary_service.DictionaryServiceError("Выберите файл .xlsx или .csv")
            content = await file.read()
            dictionary_service.create_version_from_file(db, dictionary, file.filename, content, user, comment=comment)
        else:
            payload = json.loads(grid_json or "{}")
            dictionary_service.create_version_from_grid(
                db,
                dictionary,
                headers=payload.get("headers", []),
                rows=payload.get("rows", []),
                user=user,
                comment=comment,
            )
    except (dictionary_service.DictionaryServiceError, json.JSONDecodeError) as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}", status_code=303)

@router.get("/{dict_id}", response_class=HTMLResponse, dependencies=[ViewDicts])
def dictionary_detail_page(
    dict_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    version_id: int | None = None,
):
    try:
        dictionary = dictionary_service.get_dictionary(db, dict_id)
        selected_version = (
            dictionary_service.get_version(db, dict_id, version_id)
            if version_id
            else (dictionary.active_version or (dictionary.versions[0] if dictionary.versions else None))
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    preview = (
        dictionary_service.read_version_preview(selected_version, limit=100)
        if selected_version
        else {"columns": [], "rows": [], "total": 0}
    )
    can_edit = user.has_perm(SystemPermission.DICT_MANAGE)
    row_count = (selected_version.row_count or 0) if selected_version else 0

    edit_grid = (
        dictionary_service.read_version_full_grid(selected_version, max_rows=2000)
        if (can_edit and selected_version and row_count <= 2000)
        else {"columns": ["code", "name"], "rows": [["", ""]]}
    )
    tree = folder_service.get_tree(db, scope=FolderScope.DICTIONARIES)
    return templates.TemplateResponse(
        request,
        "datasets/dictionary_detail.html",
        {
            "user": user,
            "dictionary": dictionary,
            "selected_version": selected_version,
            "preview": preview,
            "edit_grid": edit_grid,
            "can_edit": can_edit,
            "folder_options": folder_service.flatten_tree_options(tree),
        },
    )

@router.post("/{dict_id}/upload-version", dependencies=[ManageDicts])
async def upload_dictionary_version(
    dict_id: int,
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
    comment: str = Form(default=""),
):
    try:
        dictionary = dictionary_service.get_dictionary(db, dict_id)
        content = await file.read()
        ver = dictionary_service.create_version_from_file(
            db, dictionary, file.filename or "upload.xlsx", content, user, comment=comment
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except dictionary_service.DictionaryServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}?version_id={ver.id}", status_code=303)

@router.post("/{dict_id}/save-manual-version", dependencies=[ManageDicts])
def save_manual_dictionary_version(
    dict_id: int,
    db: DbSession,
    user: CurrentUser,
    grid_json: str = Form(...),
    comment: str = Form(default="Ручное редактирование"),
):
    try:
        dictionary = dictionary_service.get_dictionary(db, dict_id)
        payload = json.loads(grid_json)
        ver = dictionary_service.create_version_from_grid(
            db,
            dictionary,
            headers=payload.get("headers", []),
            rows=payload.get("rows", []),
            user=user,
            comment=comment,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (dictionary_service.DictionaryServiceError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}?version_id={ver.id}", status_code=303)

@router.post("/{dict_id}/versions/{version_id}/activate", dependencies=[ManageDicts])
def activate_dictionary_version(dict_id: int, version_id: int, db: DbSession):
    try:
        dictionary_service.activate_version(db, dict_id, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url=f"/dictionaries/{dict_id}?version_id={version_id}", status_code=303)

@router.get("/{dict_id}/versions/{version_id}/export", dependencies=[ViewDicts])
def export_dictionary_version(dict_id: int, version_id: int, db: DbSession):
    try:
        dictionary = dictionary_service.get_dictionary(db, dict_id)
        version = dictionary_service.get_version(db, dict_id, version_id)
        xlsx_bytes = dictionary_service.export_version_to_xlsx_bytes(version)
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    filename = f"{dictionary.code}_v{version.version_num}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.post("/{dict_id}/delete", dependencies=[ManageDicts])
def delete_dictionary(dict_id: int, db: DbSession):
    try:
        dataset_service.delete_dataset(db, dict_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/dictionaries", status_code=303)

@router.post("/{dict_id}/update-meta", dependencies=[ManageDicts])
def update_dictionary_meta(
    dict_id: int,
    db: DbSession,
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: str = Form(default=""),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    try:
        dictionary_service.update_dictionary_meta(
            db, dict_id, title=title, description=description, folder_id=parsed_folder_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url=f"/dictionaries/{dict_id}", status_code=303)