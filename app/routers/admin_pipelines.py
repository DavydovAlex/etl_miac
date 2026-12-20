import json
import re
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from app.database import DbSession
from app.dependencies import AdminUser
from app.enums import (
    BINDING_MODE_LABELS,
    EXPORT_FORMAT_LABELS,
    PARAM_TYPE_LABELS,
    STEP_TYPE_LABELS,
    BindingSourceMode,
    ExportFormat,
    StepType,
)
from app.models.auth import User
from app.models.catalog import Folder
from app.models.pipelines import Pipeline, PipelineExport, PipelineStep, PipelineVersion
from app.models.sources import DataSource
from app.routers.folders import build_folder_tree, flatten_tree_options

router = APIRouter(prefix="/admin/pipelines", tags=["admin-pipelines"])
templates = Jinja2Templates(directory="app/templates")

def _create_pipeline_version(
    db: DbSession,
    pipeline: Pipeline,
    user: User,
    input_params: list[dict[str, Any]],
    steps_data: list[dict[str, Any]],
    exports_data: list[dict[str, Any]] | None = None,
    comment: str | None = None,
) -> PipelineVersion:
    if not steps_data:
        raise ValueError("Добавьте хотя бы один шаг в пайплайн")

    max_ver = db.scalar(
        select(func.max(PipelineVersion.version_num)).where(
            PipelineVersion.pipeline_id == pipeline.id
        )
    )
    next_ver = (max_ver or 0) + 1

    version = PipelineVersion(
        pipeline_id=pipeline.id,
        version_num=next_ver,
        input_params=input_params,
        comment=comment.strip() if comment else None,
        created_by_id=user.id,
    )
    db.add(version)
    db.flush()

    seen_aliases: set[str] = set()
    created_steps: list[PipelineStep] = []

    for idx, raw_step in enumerate(steps_data, start=1):
        step_type = raw_step.get("step_type", StepType.SOURCE)
        alias = re.sub(r"[^a-z0-9_]", "_", str(raw_step.get("alias", "")).strip().lower()).strip("_")
        if not alias:
            alias = f"t_step_{idx}"
        if alias in seen_aliases:
            raise ValueError(f"Дублирующийся алиас таблицы: {alias}")
        seen_aliases.add(alias)

        source_id: int | None = None
        sql_text: str | None = None
        config: dict[str, Any] = {}

        if step_type == StepType.SOURCE:
            raw_src_id = raw_step.get("data_source_id")
            if not raw_src_id:
                raise ValueError(f"В шаге #{idx} не выбран источник данных")
            source_id = int(raw_src_id)
        elif step_type == StepType.SQL:
            sql_text = str(raw_step.get("sql_text", "")).strip()
            if not sql_text:
                raise ValueError(f"В шаге #{idx} не указан SQL-запрос")
        elif step_type == StepType.PYTHON:
            handler_name = str(raw_step.get("handler_name", "")).strip()
            if not handler_name:
                raise ValueError(f"В шаге #{idx} не указано имя Python-обработчика")
            config = {"handler_name": handler_name}
        else:
            raise ValueError(f"Неизвестный тип шага: {step_type}")

        step = PipelineStep(
            version_id=version.id,
            step_order=idx,
            step_type=step_type,
            alias=alias,
            data_source_id=source_id,
            sql_text=sql_text,
            config=config,
        )
        db.add(step)
        created_steps.append(step)

    # Правила финального экспорта
    valid_exports = [
        e for e in (exports_data or []) if str(e.get("source_alias", "")).strip()
    ]
    if valid_exports:
        for exp in valid_exports:
            db.add(PipelineExport(
                version_id=version.id,
                source_alias=str(exp["source_alias"]).strip().lower(),
                file_format=exp.get("file_format", ExportFormat.XLSX),
                filename_template=str(exp.get("filename_template", "")).strip() or pipeline.code,
                sheet_name=str(exp.get("sheet_name", "")).strip() or None,
            ))
    elif created_steps:
        db.add(PipelineExport(
            version_id=version.id,
            source_alias=created_steps[-1].alias,
            file_format=ExportFormat.XLSX,
            filename_template=pipeline.code,
        ))

    db.flush()
    pipeline.active_version_id = version.id
    db.commit()
    db.refresh(version)
    return version
def _parse_params(params_json: str) -> list[dict[str, Any]]:
    raw_params = json.loads(params_json or "[]")
    return [
        {
            "name": re.sub(r"[^a-z0-9_]", "_", str(p.get("name", "")).strip().lower()).strip("_"),
            "label": str(p.get("label", "")).strip() or str(p.get("name", "")).strip(),
            "type": p.get("type", "text"),
            "required": bool(p.get("required", True)),
        }
        for p in raw_params
        if str(p.get("name", "")).strip()
    ]

@router.get("", response_class=HTMLResponse)
def pipelines_admin_page(
    request: Request,
    db: DbSession,
    current_user: AdminUser,
    folder_id: int | None = None,
):
    pipelines = list(db.scalars(select(Pipeline).order_by(Pipeline.title)).all())
    all_folders = list(db.scalars(select(Folder).order_by(Folder.sort_order, Folder.name)).all())
    sources = list(db.scalars(select(DataSource).order_by(DataSource.title)).all())

    tree = build_folder_tree(all_folders, current_user)
    folder_options = flatten_tree_options(tree)

    return templates.TemplateResponse(
        request,
        "admin/pipelines.html",
        {
            "user": current_user,
            "pipelines": pipelines,
            "folder_options": folder_options,
            "selected_folder_id": folder_id,
            "sources": sources,
            "step_types": STEP_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "binding_modes": BINDING_MODE_LABELS,
            "export_formats": EXPORT_FORMAT_LABELS,
            "sources_params_map": _build_sources_params_map(sources),
        },
    )

@router.post("/create")
def create_pipeline(
    db: DbSession,
    current_user: AdminUser,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: int = Form(...),
    params_json: str = Form(default="[]"),
    steps_json: str = Form(default="[]"),
    exports_json: str = Form(default="[]"),
    comment: str = Form(default="Первоначальная версия"),
):
    clean_code = re.sub(r"[^a-z0-9_]", "_", code.strip().lower()).strip("_")
    if not clean_code:
        raise HTTPException(status_code=400, detail="Код пайплайна должен содержать латинские буквы или цифры")

    if db.scalar(select(Pipeline).where(Pipeline.code == clean_code)):
        raise HTTPException(status_code=400, detail="Пайплайн с таким кодом уже существует")

    try:
        clean_params = _parse_params(params_json)
        steps_data = json.loads(steps_json or "[]")
        exports_data = json.loads(exports_json or "[]")
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Ошибка разбора JSON параметров, шагов или экспорта")

    pipeline = Pipeline(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        folder_id=folder_id,
    )
    db.add(pipeline)
    db.flush()

    try:
        _create_pipeline_version(
            db,
            pipeline,
            current_user,
            clean_params,
            steps_data,
            exports_data=exports_data,
            comment=comment,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url=f"/admin/pipelines/{pipeline.id}", status_code=303)

@router.get("/{pipeline_id}", response_class=HTMLResponse)
def pipeline_edit_page(
    pipeline_id: int,
    request: Request,
    db: DbSession,
    current_user: AdminUser,
    version_id: int | None = None,
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден")

    selected_version = (
        db.get(PipelineVersion, version_id)
        if version_id
        else (pipeline.active_version or (pipeline.versions[0] if pipeline.versions else None))
    )

    all_folders = list(db.scalars(select(Folder).order_by(Folder.sort_order, Folder.name)).all())
    folder_options = flatten_tree_options(build_folder_tree(all_folders, current_user))
    sources = list(db.scalars(select(DataSource).order_by(DataSource.title)).all())

    initial_steps = []
    initial_exports = []
    if selected_version:
        for s in selected_version.steps:
            initial_steps.append({
                "step_type": s.step_type,
                "alias": s.alias,
                "data_source_id": str(s.data_source_id) if s.data_source_id else "",
                "sql_text": s.sql_text or "",
                "handler_name": s.config.get("handler_name", ""),
            })
        for exp in selected_version.exports:
            initial_exports.append({
                "source_alias": exp.source_alias,
                "file_format": exp.file_format,
                "filename_template": exp.filename_template,
                "sheet_name": exp.sheet_name or "",
            })

    return templates.TemplateResponse(
        request,
        "admin/pipeline_detail.html",
        {
            "user": current_user,
            "pipeline": pipeline,
            "selected_version": selected_version,
            "folder_options": folder_options,
            "sources": sources,
            "step_types": STEP_TYPE_LABELS,
            "param_types": PARAM_TYPE_LABELS,
            "binding_modes": BINDING_MODE_LABELS,
            "export_formats": EXPORT_FORMAT_LABELS,
            "initial_steps": initial_steps,
            "initial_exports": initial_exports,
            "sources_params_map": _build_sources_params_map(sources),
        },
    )

@router.post("/{pipeline_id}/new-version")
def save_pipeline_new_version(
    pipeline_id: int,
    db: DbSession,
    current_user: AdminUser,
    title: str = Form(...),
    description: str = Form(default=""),
    folder_id: int = Form(...),
    params_json: str = Form(default="[]"),
    steps_json: str = Form(default="[]"),
    exports_json: str = Form(default="[]"),
    comment: str = Form(default="Обновление конфигурации"),
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден")

    pipeline.title = title.strip()
    pipeline.description = description.strip() or None
    pipeline.folder_id = folder_id

    try:
        clean_params = _parse_params(params_json)
        steps_data = json.loads(steps_json or "[]")
        exports_data = json.loads(exports_json or "[]")
        _create_pipeline_version(
            db,
            pipeline,
            current_user,
            clean_params,
            steps_data,
            exports_data=exports_data,
            comment=comment,
        )
    except (json.JSONDecodeError, ValueError) as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url=f"/admin/pipelines/{pipeline.id}", status_code=303)

@router.post("/{pipeline_id}/versions/{version_id}/activate")
def activate_pipeline_version(
    pipeline_id: int,
    version_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    pipeline = db.get(Pipeline, pipeline_id)
    version = db.get(PipelineVersion, version_id)
    if not pipeline or not version or version.pipeline_id != pipeline.id:
        raise HTTPException(status_code=404, detail="Пайплайн или версия не найдены")

    pipeline.active_version_id = version.id
    db.commit()
    return RedirectResponse(url=f"/admin/pipelines/{pipeline.id}?version_id={version.id}", status_code=303)

@router.post("/{pipeline_id}/delete")
def delete_pipeline(
    pipeline_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден")

    db.delete(pipeline)
    db.commit()
    return RedirectResponse(url="/admin/pipelines", status_code=303)

def _build_sources_params_map(sources: list[DataSource]) -> dict[str, list[dict[str, Any]]]:
    """Карта: ID источника -> список его ожидаемых входных bind-переменных"""
    return {
        str(src.id): [
            {
                "param_name": p.param_name,
                "param_type": p.param_type,
                "default_label": p.default_label or p.param_name,
                "is_required": p.is_required,
            }
            for p in src.params
        ]
        for src in sources
    }