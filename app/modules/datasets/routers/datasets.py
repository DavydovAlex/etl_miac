from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.datasets.enums import (
    COLUMN_DATA_TYPE_LABELS,
    DATASET_KIND_LABELS,
    PARAM_TYPE_LABELS,
)
from app.modules.datasets.services import dataset_service, db_connection_service
from app.modules.folders.enums import FolderScope
from app.modules.folders.services import folder_service
import app.modules.pipelines.handlers  # noqa: F401
from app.modules.pipelines.handlers.registry import list_registered_handlers


router = APIRouter(prefix="/datasets", tags=["datasets"])
ViewDatasets = Depends(require_perm(SystemPermission.SOURCE_VIEW))
ManageDatasets = Depends(require_perm(SystemPermission.SOURCE_MANAGE))


@router.get("", response_class=HTMLResponse, dependencies=[ViewDatasets])
def datasets_page(request: Request, db: DbSession, current_user: CurrentUser):
    tree = folder_service.get_tree(db, scope=FolderScope.DATASETS)
    return templates.TemplateResponse(
        request,
        "datasets/list.html",
        {
            "user": current_user,
            "datasets": dataset_service.list_datasets(db),
            "connections": db_connection_service.list_connections(db),
            "folder_options": folder_service.flatten_tree_options(tree),
            "dataset_kinds": DATASET_KIND_LABELS,
            "field_types": COLUMN_DATA_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "python_handlers": list_registered_handlers()
        },
    )


@router.post("/create", dependencies=[ManageDatasets])
def create_dataset(
    db: DbSession,
    current_user: CurrentUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    kind: str = Form(...),
    folder_id: str = Form(default=""),
    fields_json: str = Form(default="[]"),
    params_json: str = Form(default="[]"),
    connection_id: str = Form(default=""),
    sql_text: str = Form(default=""),
    split_column: str = Form(default=""),
    chunk_size: int = Form(default=50000),
    allowed_ext: str = Form(default=".xlsx, .csv"),
    sheet_name: str = Form(default=""),
    csv_delimiter: str = Form(default="auto"),
    handler_name: str = Form(default=""),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    parsed_conn_id = int(connection_id) if connection_id.strip() else None

    try:
        dataset_service.create_dataset(
            db=db,
            created_by_id=current_user.id,
            code=code,
            title=title,
            description=description,
            kind=kind,
            folder_id=parsed_folder_id,
            fields_json=fields_json,
            params_json=params_json,
            connection_id=parsed_conn_id,
            sql_text=sql_text,
            split_column=split_column,
            chunk_size=chunk_size,
            allowed_extensions=allowed_ext,
            sheet_name=sheet_name,
            csv_delimiter=csv_delimiter,
            handler_name=handler_name,
        )
    except dataset_service.DatasetServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url="/datasets", status_code=303)


@router.get("/{dataset_id}", response_class=HTMLResponse, dependencies=[ViewDatasets])
def dataset_detail_page(
    dataset_id: int,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    try:
        dataset = dataset_service.get_dataset(db, dataset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    ver = dataset.active_version
    initial_fields = [
        {
            "field_name": c.field_name,
            "source_column_name": c.source_column_name or "",
            "column_index": c.column_index or "",
            "data_type": c.data_type,
            "is_required": c.is_required,
            "description": c.description or "",
        }
        for c in (ver.columns if ver else [])
    ]
    initial_params = [
        {
            "param_name": p.param_name,
            "param_type": p.param_type,
            "default_label": p.default_label or "",
            "is_required": p.is_required,
        }
        for p in (ver.params if ver else [])
    ]

    tree = folder_service.get_tree(db, scope=FolderScope.DATASETS)
    return templates.TemplateResponse(
        request,
        "datasets/detail.html",
        {
            "user": current_user,
            "dataset": dataset,
            "version": ver,
            "connections": db_connection_service.list_connections(db),
            "folder_options": folder_service.flatten_tree_options(tree),
            "dataset_kinds": DATASET_KIND_LABELS,
            "field_types": COLUMN_DATA_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "initial_fields": initial_fields,
            "initial_params": initial_params,
            "python_handlers": list_registered_handlers()
        },
    )


@router.post("/{dataset_id}/update", dependencies=[ManageDatasets])
def update_dataset(
    dataset_id: int,
    db: DbSession,
    current_user: CurrentUser,
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: str = Form(default=""),
    comment: str = Form(default=""),
    fields_json: str = Form(default="[]"),
    params_json: str = Form(default="[]"),
    connection_id: str = Form(default=""),
    sql_text: str = Form(default=""),
    split_column: str = Form(default=""),
    chunk_size: int = Form(default=50000),
    allowed_ext: str = Form(default=".xlsx, .csv"),
    sheet_name: str = Form(default=""),
    csv_delimiter: str = Form(default="auto"),
    handler_name: str = Form(default=""),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    parsed_conn_id = int(connection_id) if connection_id.strip() else None

    try:
        dataset_service.create_new_dataset_version(
            db=db,
            dataset_id=dataset_id,
            created_by_id=current_user.id,
            title=title,
            description=description,
            folder_id=parsed_folder_id,
            comment=comment.strip() or None,
            fields_json=fields_json,
            params_json=params_json,
            connection_id=parsed_conn_id,
            sql_text=sql_text,
            split_column=split_column,
            chunk_size=chunk_size,
            allowed_extensions=allowed_ext,
            sheet_name=sheet_name,
            csv_delimiter=csv_delimiter,
            handler_name=handler_name,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except dataset_service.DatasetServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/datasets/{dataset_id}", status_code=303)


@router.post("/{dataset_id}/delete", dependencies=[ManageDatasets])
def delete_dataset(dataset_id: int, db: DbSession):
    try:
        dataset_service.delete_dataset(db, dataset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/datasets", status_code=303)