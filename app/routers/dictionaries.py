import json
import re
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.database import DbSession
from app.dependencies import CurrentUser, require_role
from app.enums import SystemRole
from app.models.auth import User
from app.models.catalog import Dictionary, DictionaryVersion
from app.services.dictionary_service import (
    create_version_from_file,
    create_version_from_grid,
    export_version_to_xlsx_bytes,
    read_version_full_grid,
    read_version_preview,
)

router = APIRouter(prefix="/dictionaries", tags=["dictionaries"])
templates = Jinja2Templates(directory="app/templates")

EditorUser = Annotated[User, Depends(require_role(SystemRole.EDITOR))]

@router.get("", response_class=HTMLResponse)
def dictionaries_list_page(
    request: Request,
    db: DbSession,
    user: CurrentUser,
):
    dictionaries = list(db.scalars(select(Dictionary).order_by(Dictionary.title)).all())
    can_edit = user.has_role(SystemRole.EDITOR) or user.is_admin
    return templates.TemplateResponse(
        request,
        "dictionaries/list.html",
        {
            "user": user,
            "dictionaries": dictionaries,
            "can_edit": can_edit,
        },
    )

@router.post("/create")
async def create_dictionary(
    db: DbSession,
    user: EditorUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    mode: str = Form(default="file"),  # "file" или "manual"
    file: UploadFile | None = File(default=None),
    grid_json: str = Form(default=""),
    comment: str = Form(default="Первоначальная загрузка"),
):
    clean_code = re.sub(r"[^a-z0-9_]", "_", code.strip().lower()).strip("_")
    if not clean_code:
        raise HTTPException(status_code=400, detail="Код справочника должен содержать латинские буквы или цифры")

    if db.scalar(select(Dictionary).where(Dictionary.code == clean_code)):
        raise HTTPException(status_code=400, detail="Справочник с таким кодом уже существует")

    dictionary = Dictionary(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
    )
    db.add(dictionary)
    db.flush()

    try:
        if mode == "file":
            if not file or not file.filename:
                raise ValueError("Выберите файл .xlsx или .csv")
            content = await file.read()
            create_version_from_file(db, dictionary, file.filename, content, user, comment=comment)
        else:
            payload = json.loads(grid_json or "{}")
            create_version_from_grid(
                db,
                dictionary,
                headers=payload.get("headers", []),
                rows=payload.get("rows", []),
                user=user,
                comment=comment,
            )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}", status_code=303)

@router.get("/{dict_id}", response_class=HTMLResponse)
def dictionary_detail_page(
    dict_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    version_id: int | None = None,
):
    dictionary = db.get(Dictionary, dict_id)
    if not dictionary:
        raise HTTPException(status_code=404, detail="Справочник не найден")

    selected_version: DictionaryVersion | None = None
    if version_id:
        selected_version = db.get(DictionaryVersion, version_id)
        if not selected_version or selected_version.dictionary_id != dictionary.id:
            raise HTTPException(status_code=404, detail="Версия не найдена")
    else:
        selected_version = dictionary.active_version or (dictionary.versions[0] if dictionary.versions else None)

    preview = read_version_preview(selected_version, limit=100) if selected_version else {"columns": [], "rows": [], "total": 0}
    can_edit = user.has_role(SystemRole.EDITOR) or user.is_admin

    # Для ручного редактора подгружаем полную таблицу только если строк не слишком много (до 2000)
    edit_grid = (
        read_version_full_grid(selected_version, max_rows=2000)
        if (can_edit and selected_version and selected_version.row_count <= 2000)
        else {"columns": ["code", "name"], "rows": [["", ""]]}
    )

    return templates.TemplateResponse(
        request,
        "dictionaries/detail.html",
        {
            "user": user,
            "dictionary": dictionary,
            "selected_version": selected_version,
            "preview": preview,
            "edit_grid": edit_grid,
            "can_edit": can_edit,
        },
    )

@router.post("/{dict_id}/upload-version")
async def upload_dictionary_version(
    dict_id: int,
    db: DbSession,
    user: EditorUser,
    file: UploadFile = File(...),
    comment: str = Form(default=""),
):
    dictionary = db.get(Dictionary, dict_id)
    if not dictionary:
        raise HTTPException(status_code=404, detail="Справочник не найден")

    try:
        content = await file.read()
        ver = create_version_from_file(db, dictionary, file.filename or "upload.xlsx", content, user, comment=comment)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}?version_id={ver.id}", status_code=303)

@router.post("/{dict_id}/save-manual-version")
def save_manual_dictionary_version(
    dict_id: int,
    db: DbSession,
    user: EditorUser,
    grid_json: str = Form(...),
    comment: str = Form(default="Ручное редактирование"),
):
    dictionary = db.get(Dictionary, dict_id)
    if not dictionary:
        raise HTTPException(status_code=404, detail="Справочник не найден")

    try:
        payload = json.loads(grid_json)
        ver = create_version_from_grid(
            db,
            dictionary,
            headers=payload.get("headers", []),
            rows=payload.get("rows", []),
            user=user,
            comment=comment,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url=f"/dictionaries/{dictionary.id}?version_id={ver.id}", status_code=303)

@router.post("/{dict_id}/versions/{version_id}/activate")
def activate_dictionary_version(
    dict_id: int,
    version_id: int,
    db: DbSession,
    user: EditorUser,
):
    dictionary = db.get(Dictionary, dict_id)
    version = db.get(DictionaryVersion, version_id)
    if not dictionary or not version or version.dictionary_id != dictionary.id:
        raise HTTPException(status_code=404, detail="Справочник или версия не найдены")

    dictionary.active_version_id = version.id
    db.commit()
    return RedirectResponse(url=f"/dictionaries/{dictionary.id}?version_id={version.id}", status_code=303)

@router.get("/{dict_id}/versions/{version_id}/export")
def export_dictionary_version(
    dict_id: int,
    version_id: int,
    db: DbSession,
    user: CurrentUser,
):
    dictionary = db.get(Dictionary, dict_id)
    version = db.get(DictionaryVersion, version_id)
    if not dictionary or not version or version.dictionary_id != dictionary.id:
        raise HTTPException(status_code=404, detail="Справочник или версия не найдены")

    xlsx_bytes = export_version_to_xlsx_bytes(version)
    filename = f"{dictionary.code}_v{version.version_num}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.post("/{dict_id}/delete")
def delete_dictionary(
    dict_id: int,
    db: DbSession,
    user: EditorUser,
):
    dictionary = db.get(Dictionary, dict_id)
    if not dictionary:
        raise HTTPException(status_code=404, detail="Справочник не найден")

    db.delete(dictionary)
    db.commit()
    return RedirectResponse(url="/dictionaries", status_code=303)