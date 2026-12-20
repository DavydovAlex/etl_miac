import json
import re
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.database import DbSession
from app.dependencies import AdminUser
from app.enums import FIELD_DATA_TYPE_LABELS, PARAM_TYPE_LABELS, SOURCE_TYPE_LABELS, SourceType
from app.models.catalog import Dictionary
from app.models.sources import DataSource, DataSourceField, DataSourceParam, DbConnection

router = APIRouter(prefix="/admin/sources", tags=["admin-sources"])
templates = Jinja2Templates(directory="app/templates")

def _parse_and_attach_fields(source: DataSource, raw_fields: list[dict[str, Any]]) -> None:
    for idx, f in enumerate(raw_fields, start=1):
        fname = re.sub(r"[^a-zA-Z0-9_]", "_", str(f.get("field_name", "")).strip().lower()).strip("_")
        if not fname:
            continue

        raw_idx = str(f.get("column_index", "")).strip()
        col_idx = int(raw_idx) if raw_idx.isdigit() and int(raw_idx) > 0 else None

        source.fields.append(
            DataSourceField(
                field_name=fname,
                source_column_name=str(f.get("source_column_name", "")).strip() or None,
                column_index=col_idx,
                data_type=f.get("data_type", "string"),
                is_required=bool(f.get("is_required", True)),
                description=str(f.get("description", "")).strip() or None,
                sort_order=idx,
            )
        )

def _parse_and_attach_params(source: DataSource, raw_params: list[dict[str, Any]]) -> None:
    for idx, p in enumerate(raw_params, start=1):
        pname = re.sub(r"[^a-zA-Z0-9_]", "_", str(p.get("param_name", "")).strip()).strip("_")
        if not pname:
            continue

        source.params.append(
            DataSourceParam(
                param_name=pname,
                param_type=p.get("param_type", "text"),
                default_label=str(p.get("default_label", "")).strip() or pname,
                is_required=bool(p.get("is_required", True)),
                sort_order=idx,
            )
        )

@router.get("", response_class=HTMLResponse)
def sources_page(
    request: Request,
    db: DbSession,
    current_user: AdminUser,
):
    sources = list(db.scalars(select(DataSource).order_by(DataSource.id.desc())).all())
    connections = list(db.scalars(select(DbConnection).order_by(DbConnection.name)).all())
    dictionaries = list(db.scalars(select(Dictionary).order_by(Dictionary.title)).all())

    return templates.TemplateResponse(
        request,
        "admin/sources.html",
        {
            "user": current_user,
            "sources": sources,
            "connections": connections,
            "dictionaries": dictionaries,
            "source_types": SOURCE_TYPE_LABELS,
            "field_types": FIELD_DATA_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
        },
    )

@router.post("/create")
def create_source(
    db: DbSession,
    current_user: AdminUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    source_type: str = Form(...),
    fields_json: str = Form(default="[]"),
    params_json: str = Form(default="[]"),
    # Поля для db_query
    connection_id: str = Form(default=""),
    sql_text: str = Form(default=""),
    split_column: str = Form(default=""),
    chunk_size: int = Form(default=50000),
    # Поля для file_upload
    allowed_ext: str = Form(default=".xlsx, .csv"),
    sheet_name: str = Form(default=""),
    csv_delimiter: str = Form(default="auto"),
    # Поля для dictionary
    dictionary_id: str = Form(default=""),
    # Поля для selenium
    scraper_name: str = Form(default=""),
    default_params: str = Form(default="{}"),
):
    clean_code = re.sub(r"[^a-z0-9_]", "_", code.strip().lower()).strip("_")
    if not clean_code:
        raise HTTPException(status_code=400, detail="Код источника должен содержать латинские буквы или цифры")

    if db.scalar(select(DataSource).where(DataSource.code == clean_code)):
        raise HTTPException(status_code=400, detail="Источник с таким кодом уже существует")

    try:
        raw_fields = json.loads(fields_json or "[]")
        raw_params = json.loads(params_json or "[]")
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Ошибка разбора списка полей или параметров")

    parsed_conn_id: int | None = None
    parsed_dict_id: int | None = None
    final_sql: str | None = None
    config: dict[str, Any] = {}

    if source_type == SourceType.DB_QUERY:
        parsed_conn_id = int(connection_id) if connection_id.strip() else None
        final_sql = sql_text.strip() or None
        if not final_sql:
            raise HTTPException(status_code=400, detail="Укажите текст SQL-запроса")
        config = {
            "split_column": split_column.strip() or None,
            "chunk_size": chunk_size,
        }

    elif source_type == SourceType.FILE_UPLOAD:
        exts = [e.strip().lower() for e in allowed_ext.split(",") if e.strip()]
        config = {
            "allowed_ext": exts or [".xlsx", ".csv"],
            "sheet_name": sheet_name.strip() or None,
            "csv_delimiter": csv_delimiter.strip() or "auto",
        }

    elif source_type == SourceType.DICTIONARY:
        if not dictionary_id.strip():
            raise HTTPException(status_code=400, detail="Выберите справочник портала")
        parsed_dict_id = int(dictionary_id)
        config = {"use_latest": True}

    elif source_type == SourceType.SELENIUM:
        if not scraper_name.strip():
            raise HTTPException(status_code=400, detail="Укажите имя обработчика (парсера) Selenium")
        try:
            params_obj = json.loads(default_params.strip() or "{}")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Некорректный JSON в параметрах парсера")
        config = {
            "scraper_name": scraper_name.strip(),
            "default_params": params_obj,
        }
    else:
        raise HTTPException(status_code=400, detail="Неизвестный тип источника")

    source = DataSource(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        source_type=source_type,
        connection_id=parsed_conn_id,
        sql_text=final_sql,
        dictionary_id=parsed_dict_id,
        config=config,
    )
    db.add(source)
    db.flush()

    _parse_and_attach_fields(source, raw_fields)
    _parse_and_attach_params(source, raw_params)

    db.commit()
    return RedirectResponse(url="/admin/sources", status_code=303)

@router.get("/{source_id}", response_class=HTMLResponse)
def source_edit_page(
    source_id: int,
    request: Request,
    db: DbSession,
    current_user: AdminUser,
):
    source = db.get(DataSource, source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Источник не найден")

    connections = list(db.scalars(select(DbConnection).order_by(DbConnection.name)).all())
    dictionaries = list(db.scalars(select(Dictionary).order_by(Dictionary.title)).all())

    initial_fields = [
        {
            "field_name": f.field_name,
            "source_column_name": f.source_column_name or "",
            "column_index": f.column_index or "",
            "data_type": f.data_type,
            "is_required": f.is_required,
            "description": f.description or "",
        }
        for f in source.fields
    ]

    initial_params = [
        {
            "param_name": p.param_name,
            "param_type": p.param_type,
            "default_label": p.default_label or "",
            "is_required": p.is_required,
        }
        for p in source.params
    ]

    return templates.TemplateResponse(
        request,
        "admin/source_detail.html",
        {
            "user": current_user,
            "source": source,
            "connections": connections,
            "dictionaries": dictionaries,
            "source_types": SOURCE_TYPE_LABELS,
            "field_types": FIELD_DATA_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "initial_fields": initial_fields,
            "initial_params": initial_params,
        },
    )

@router.post("/{source_id}/update")
def update_source(
    source_id: int,
    db: DbSession,
    current_user: AdminUser,
    title: str = Form(...),
    description: str = Form(default=""),
    fields_json: str = Form(default="[]"),
    params_json: str = Form(default="[]"),
    # Поля для db_query
    connection_id: str = Form(default=""),
    sql_text: str = Form(default=""),
    split_column: str = Form(default=""),
    chunk_size: int = Form(default=50000),
    # Поля для file_upload
    allowed_ext: str = Form(default=".xlsx, .csv"),
    sheet_name: str = Form(default=""),
    csv_delimiter: str = Form(default="auto"),
    # Поля для dictionary
    dictionary_id: str = Form(default=""),
    # Поля для selenium
    scraper_name: str = Form(default=""),
    default_params: str = Form(default="{}"),
):
    source = db.get(DataSource, source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Источник не найден")

    try:
        raw_fields = json.loads(fields_json or "[]")
        raw_params = json.loads(params_json or "[]")
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Ошибка разбора списка полей или параметров")

    source.title = title.strip()
    source.description = description.strip() or None

    if source.source_type == SourceType.DB_QUERY:
        source.connection_id = int(connection_id) if connection_id.strip() else None
        source.sql_text = sql_text.strip() or None
        if not source.sql_text:
            raise HTTPException(status_code=400, detail="Укажите текст SQL-запроса")
        source.config = {
            "split_column": split_column.strip() or None,
            "chunk_size": chunk_size,
        }

    elif source.source_type == SourceType.FILE_UPLOAD:
        exts = [e.strip().lower() for e in allowed_ext.split(",") if e.strip()]
        source.config = {
            "allowed_ext": exts or [".xlsx", ".csv"],
            "sheet_name": sheet_name.strip() or None,
            "csv_delimiter": csv_delimiter.strip() or "auto",
        }

    elif source.source_type == SourceType.DICTIONARY:
        if not dictionary_id.strip():
            raise HTTPException(status_code=400, detail="Выберите справочник портала")
        source.dictionary_id = int(dictionary_id)

    elif source.source_type == SourceType.SELENIUM:
        if not scraper_name.strip():
            raise HTTPException(status_code=400, detail="Укажите имя обработчика (парсера) Selenium")
        try:
            params_obj = json.loads(default_params.strip() or "{}")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Некорректный JSON в параметрах парсера")
        source.config = {
            "scraper_name": scraper_name.strip(),
            "default_params": params_obj,
        }

    source.fields.clear()
    source.params.clear()
    db.flush()

    _parse_and_attach_fields(source, raw_fields)
    _parse_and_attach_params(source, raw_params)

    db.commit()
    return RedirectResponse(url=f"/admin/sources/{source.id}", status_code=303)

@router.post("/{source_id}/delete")
def delete_source(
    source_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    source = db.get(DataSource, source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Источник не найден")

    db.delete(source)
    db.commit()
    return RedirectResponse(url="/admin/sources", status_code=303)