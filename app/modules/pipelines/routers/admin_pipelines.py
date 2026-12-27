from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.datasets.services import dataset_service
from app.modules.folders.enums import FolderScope
from app.modules.folders.services import folder_service
from app.modules.datasets.enums import DATASET_KIND_LABELS, PARAM_TYPE_LABELS
from app.modules.pipelines.enums import (
    BINDING_MODE_LABELS,
    DATAMART_MODE_LABELS,
    EXPORT_FORMAT_LABELS,
    STEP_TYPE_LABELS,
)
from app.modules.pipelines.services import pipeline_service
import app.modules.pipelines.handlers
from app.modules.pipelines.handlers.registry import list_registered_handlers

router = APIRouter(prefix="/admin/pipelines", tags=["admin-pipelines"])
ViewPipelines = Depends(require_perm(SystemPermission.PIPELINE_VIEW))
ManagePipelines = Depends(require_perm(SystemPermission.PIPELINE_MANAGE))


@router.get("", response_class=HTMLResponse, dependencies=[ViewPipelines])
def pipelines_admin_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    folder_id: int | None = None,
):
    tree = folder_service.get_tree(db, scope=FolderScope.PIPELINES)
    datasets = dataset_service.list_datasets(db)

    return templates.TemplateResponse(
        request,
        "pipelines/admin_list.html",
        {
            "user": current_user,
            "pipelines": pipeline_service.list_pipelines(db),
            "folder_options": folder_service.flatten_tree_options(tree),
            "selected_folder_id": folder_id,
            "datasets": datasets,
            "step_types": STEP_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "binding_modes": BINDING_MODE_LABELS,
            "export_formats": EXPORT_FORMAT_LABELS,
            "datasets_params_map": pipeline_service.build_datasets_params_map(datasets),
            "dataset_kinds": DATASET_KIND_LABELS,
            "datamart_modes": DATAMART_MODE_LABELS,
            "python_handlers": list_registered_handlers()
        },
    )


@router.post("/create", dependencies=[ManagePipelines])
def create_pipeline(
    db: DbSession,
    current_user: CurrentUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: str = Form(default=""),
    steps_json: str = Form(default="[]"),
    exports_json: str = Form(default="[]"),
    comment: str = Form(default="Первоначальная версия"),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    try:
        pipeline = pipeline_service.create_pipeline(
            db,
            current_user,
            code,
            title,
            description,
            parsed_folder_id,
            steps_json,
            exports_json,
            comment=comment,
        )
    except pipeline_service.PipelineServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/admin/pipelines/{pipeline.id}", status_code=303)


@router.get("/{pipeline_id}", response_class=HTMLResponse, dependencies=[ViewPipelines])
def pipeline_edit_page(
    pipeline_id: int,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    version_id: int | None = None,
):
    try:
        pipeline = pipeline_service.get_pipeline(db, pipeline_id)
        selected_version = (
            pipeline_service.get_version(db, pipeline_id, version_id)
            if version_id
            else (pipeline.active_version or (pipeline.versions[0] if pipeline.versions else None))
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    tree = folder_service.get_tree(db, scope=FolderScope.PIPELINES)
    datasets = dataset_service.list_datasets(db)

    initial_steps = []
    initial_exports = []
    if selected_version:
        for s in selected_version.steps:
            cfg = s.config or {}
            row_driver = cfg.get("row_driver") or {}
            initial_steps.append({
                "step_type": s.step_type,
                "alias": s.alias,
                "dataset_id": str(s.dataset_id) if s.dataset_id else "",
                "dataset_version_id": str(s.dataset_version_id) if s.dataset_version_id else "",
                "sql_text": s.sql_text or "",
                "handler_name": s.handler_name or "",
                "row_source_alias": row_driver.get("source_alias", ""),
                "row_batch_size": str(row_driver.get("batch_size") or 1),
                "row_deduplicate": bool(row_driver.get("deduplicate", False)),
                "dm_source_alias": cfg.get("source_alias", ""),
                "dm_target_table": cfg.get("target_table", s.alias),
                "dm_write_mode": cfg.get("write_mode", "replace_slice"),
                "dm_slice_column": cfg.get("slice_column", ""),
                "dm_slice_param": cfg.get("slice_param", ""),
                "dm_index_columns": cfg.get("index_columns", ""),
                "inputs": [
                    {
                        "param_name": inp.param_name,
                        "source_mode": inp.source_mode,
                        "label": inp.label or "",
                        "param_type": inp.param_type,
                        "is_required": inp.is_required,
                        "ref_step_order": str(inp.ref_step_order or ""),
                        "ref_param_name": inp.ref_param_name or "",
                        "ref_table_alias": inp.ref_table_alias or "",
                        "ref_column_name": inp.ref_column_name or "",
                    }
                    for inp in s.inputs
                ],
                "dataset_kinds": DATASET_KIND_LABELS,
            })
        for exp in selected_version.exports:
            initial_exports.append({
                "source_alias": exp.source_alias,
                "file_format": exp.file_format,
                "filename_template": exp.filename_template,
                "sheet_name": exp.sheet_name or "",
                "max_rows_per_file": str(exp.max_rows_per_file or ""),
                "csv_delimiter": exp.csv_delimiter or ";",
            })

    return templates.TemplateResponse(
        request,
        "pipelines/admin_detail.html",
        {
            "user": current_user,
            "pipeline": pipeline,
            "selected_version": selected_version,
            "folder_options": folder_service.flatten_tree_options(tree),
            "datasets": datasets,
            "step_types": STEP_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "binding_modes": BINDING_MODE_LABELS,
            "export_formats": EXPORT_FORMAT_LABELS,
            "initial_steps": initial_steps,
            "initial_exports": initial_exports,
            "datasets_params_map": pipeline_service.build_datasets_params_map(datasets),
            "datamart_modes": DATAMART_MODE_LABELS,
            "python_handlers": list_registered_handlers()
        },
    )


@router.post("/{pipeline_id}/new-version", dependencies=[ManagePipelines])
def save_pipeline_new_version(
    pipeline_id: int,
    db: DbSession,
    current_user: CurrentUser,
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: str = Form(default=""),
    steps_json: str = Form(default="[]"),
    exports_json: str = Form(default="[]"),
    comment: str = Form(default="Обновление конфигурации"),
):
    parsed_folder_id = int(folder_id) if folder_id.strip() else None
    try:
        pipeline_service.save_new_version(
            db,
            pipeline_id,
            current_user,
            title,
            description,
            parsed_folder_id,
            steps_json,
            exports_json,
            comment=comment,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except pipeline_service.PipelineServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/admin/pipelines/{pipeline_id}", status_code=303)


@router.post("/{pipeline_id}/versions/{version_id}/activate", dependencies=[ManagePipelines])
def activate_pipeline_version(pipeline_id: int, version_id: int, db: DbSession):
    try:
        pipeline_service.activate_version(db, pipeline_id, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url=f"/admin/pipelines/{pipeline_id}?version_id={version_id}", status_code=303)


@router.post("/{pipeline_id}/delete", dependencies=[ManagePipelines])
def delete_pipeline(pipeline_id: int, db: DbSession):
    try:
        pipeline_service.delete_pipeline(db, pipeline_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/admin/pipelines", status_code=303)