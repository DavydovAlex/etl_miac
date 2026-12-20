from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from app.config import settings
from app.database import DbSession
from app.dependencies import AdminUser, CurrentUser
from app.enums import BindingSourceMode, SourceType, StepType
from app.models.auth import User
from app.models.pipelines import Pipeline, PipelineRun
# from app.services.pipeline_runner import execute_pipeline_run

router = APIRouter(prefix="/pipelines", tags=["pipelines-run"])
templates = Jinja2Templates(directory="app/templates")

def _check_pipeline_access(pipeline: Pipeline, user: User) -> None:
    if user.is_admin:
        return
    folder = pipeline.folder
    if folder and folder.roles:
        user_role_ids = {r.id for r in user.roles}
        if not ({r.id for r in folder.roles} & user_role_ids):
            raise HTTPException(status_code=403, detail="У вас нет прав на запуск этого отчета")

def _get_step_manual_groups(pipeline: Pipeline) -> list[dict[str, Any]]:
    """Собирает ручные параметры по шагам (из step.bindings или напрямую из data_source.params)"""
    if not pipeline.active_version:
        return []

    groups: list[dict[str, Any]] = []
    for step in pipeline.active_version.steps:
        step_title = step.data_source.title if step.data_source else f"Шаг #{step.step_order} ({step.alias})"
        fields: list[dict[str, Any]] = []

        if step.bindings:
            for b in step.bindings:
                if b.source_mode == BindingSourceMode.MANUAL:
                    fields.append({
                        "field_key": f"step_{step.step_order}__{b.param_name}",
                        "param_name": b.param_name,
                        "label": b.label or b.param_name,
                        "type": b.param_type,
                        "required": b.is_required,
                    })
        elif step.step_type == StepType.SOURCE and step.data_source and step.data_source.params:
            # Фоллбэк: если в шаге привязки не заданы, берем объявленные параметры самого источника
            for p in step.data_source.params:
                fields.append({
                    "field_key": f"step_{step.step_order}__{p.param_name}",
                    "param_name": p.param_name,
                    "label": p.default_label or p.param_name,
                    "type": p.param_type,
                    "required": p.is_required,
                })

        if fields:
            groups.append({
                "step_order": step.step_order,
                "step_title": step_title,
                "fields": fields,
            })

    if not groups and pipeline.active_version.input_params:
        groups.append({
            "step_order": 0,
            "step_title": "Общие параметры отчета",
            "fields": [
                {
                    "field_key": p["name"],
                    "param_name": p["name"],
                    "label": p.get("label") or p["name"],
                    "type": p.get("type", "text"),
                    "required": bool(p.get("required", True)),
                }
                for p in pipeline.active_version.input_params
            ],
        })

    return groups

def _get_file_upload_steps(pipeline: Pipeline) -> list[dict[str, Any]]:
    if not pipeline.active_version:
        return []
    result = []
    for step in pipeline.active_version.steps:
        if (
            step.step_type == StepType.SOURCE
            and step.data_source
            and step.data_source.source_type == SourceType.FILE_UPLOAD
        ):
            result.append({
                "step_order": step.step_order,
                "alias": step.alias,
                "source_code": step.data_source.code,
                "title": step.data_source.title,
                "allowed_ext": ", ".join(step.data_source.config.get("allowed_ext", [".xlsx", ".csv"])),
                "fields": [
                    {
                        "name": f.field_name,
                        "source_name": f.source_column_name,
                        "col_idx": f.column_index,
                        "type": f.data_type,
                        "required": f.is_required,
                        "desc": f.description,
                    }
                    for f in step.data_source.fields
                ],
            })
    return result

def _get_queue_positions(db: DbSession) -> dict[int, int]:
    """Возвращает словарь {run_id: номер_в_очереди} для всех задач в статусе pending"""
    pending_ids = list(
        db.scalars(
            select(PipelineRun.id)
            .where(PipelineRun.status == "pending")
            .order_by(PipelineRun.id.asc())
        ).all()
    )
    return {run_id: idx for idx, run_id in enumerate(pending_ids, start=1)}

@router.get("/runs/my", response_class=HTMLResponse)
def my_runs_page(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    status: str = "",
):
    query = select(PipelineRun).where(PipelineRun.started_by_id == user.id)
    if status:
        query = query.where(PipelineRun.status == status)
    runs = list(db.scalars(query.order_by(PipelineRun.id.desc()).limit(100)).all())

    return templates.TemplateResponse(
        request,
        "pipelines/runs_list.html",
        {
            "user": user,
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
            "page_title": "Мои запуски отчетов",
            "poll_url": f"/pipelines/runs/my-table?status={status}",
            "filter_url": "/pipelines/runs/my",
            "selected_status": status,
            "show_user": False,
        },
    )

@router.get("/runs/my-table", response_class=HTMLResponse)
def my_runs_partial(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    status: str = "",
):
    query = select(PipelineRun).where(PipelineRun.started_by_id == user.id)
    if status:
        query = query.where(PipelineRun.status == status)
    runs = list(db.scalars(query.order_by(PipelineRun.id.desc()).limit(100)).all())

    return templates.TemplateResponse(
        request,
        "partials/global_runs_table.html",
        {
            "user": user,
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
            "poll_url": f"/pipelines/runs/my-table?status={status}",
            "show_user": False,
        },
    )

@router.get("/runs/all", response_class=HTMLResponse)
def all_runs_page(
    request: Request,
    db: DbSession,
    admin: AdminUser,
    status: str = "",
):
    query = select(PipelineRun)
    if status:
        query = query.where(PipelineRun.status == status)
    runs = list(db.scalars(query.order_by(PipelineRun.id.desc()).limit(200)).all())

    return templates.TemplateResponse(
        request,
        "pipelines/runs_list.html",
        {
            "user": admin,
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
            "page_title": "Все запуски и очередь (Администрирование)",
            "poll_url": f"/pipelines/runs/all-table?status={status}",
            "filter_url": "/pipelines/runs/all",
            "selected_status": status,
            "show_user": True,
        },
    )

@router.get("/runs/all-table", response_class=HTMLResponse)
def all_runs_partial(
    request: Request,
    db: DbSession,
    admin: AdminUser,
    status: str = "",
):
    query = select(PipelineRun)
    if status:
        query = query.where(PipelineRun.status == status)
    runs = list(db.scalars(query.order_by(PipelineRun.id.desc()).limit(200)).all())

    return templates.TemplateResponse(
        request,
        "partials/global_runs_table.html",
        {
            "user": admin,
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
            "poll_url": f"/pipelines/runs/all-table?status={status}",
            "show_user": True,
        },
    )

@router.get("/{pipeline_id}/run", response_class=HTMLResponse)
def pipeline_run_page(
    pipeline_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден")
    _check_pipeline_access(pipeline, user)

    runs_query = select(PipelineRun).where(PipelineRun.pipeline_id == pipeline.id)
    if not user.is_admin:
        runs_query = runs_query.where(PipelineRun.started_by_id == user.id)
    runs = list(db.scalars(runs_query.order_by(PipelineRun.id.desc()).limit(20)).all())

    return templates.TemplateResponse(
        request,
        "pipelines/run.html",
        {
            "user": user,
            "pipeline": pipeline,
            "version": pipeline.active_version,
            "param_groups": _get_step_manual_groups(pipeline),
            "file_steps": _get_file_upload_steps(pipeline),
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
        },
    )

@router.post("/{pipeline_id}/run")
async def start_pipeline_run(
    pipeline_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: DbSession,
    user: CurrentUser,
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline or not pipeline.active_version:
        raise HTTPException(status_code=404, detail="Пайплайн или его активная версия не найдены")
    _check_pipeline_access(pipeline, user)

    form_data = await request.form()
    params_values: dict[str, Any] = {}

    for group in _get_step_manual_groups(pipeline):
        for fld in group["fields"]:
            fkey = fld["field_key"]
            val = form_data.get(f"param_{fkey}")
            if fld["required"] and (val is None or str(val).strip() == ""):
                raise HTTPException(status_code=400, detail=f"Заполните обязательный параметр: {fld['label']}")
            params_values[fkey] = str(val).strip() if val is not None else ""

    input_dir = Path(settings.STORAGE_ROOT) / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)

    for fstep in _get_file_upload_steps(pipeline):
        field_key = f"file_step_{fstep['step_order']}"
        upload = form_data.get(field_key)
        if not upload or not getattr(upload, "filename", None):
            raise HTTPException(status_code=400, detail=f"Прикрепите файл для шага: {fstep['title']}")

        saved_path = input_dir / f"p{pipeline.id}_u{user.id}_s{fstep['step_order']}_{upload.filename}"
        content = await upload.read()
        saved_path.write_bytes(content)

        params_values[f"__file_step_{fstep['step_order']}"] = str(saved_path)
        params_values[f"__file_{fstep['source_code']}"] = str(saved_path)

    run = PipelineRun(
        pipeline_id=pipeline.id,
        pipeline_version_id=pipeline.active_version.id,
        started_by_id=user.id,
        status="pending",
        params_values=params_values,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # background_tasks.add_task(execute_pipeline_run, run.id)
    return RedirectResponse(url=f"/pipelines/{pipeline.id}/run", status_code=303)

@router.get("/{pipeline_id}/runs-table", response_class=HTMLResponse)
def pipeline_runs_partial(
    pipeline_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден")
    _check_pipeline_access(pipeline, user)

    runs_query = select(PipelineRun).where(PipelineRun.pipeline_id == pipeline.id)
    if not user.is_admin:
        runs_query = runs_query.where(PipelineRun.started_by_id == user.id)
    runs = list(db.scalars(runs_query.order_by(PipelineRun.id.desc()).limit(20)).all())

    return templates.TemplateResponse(
        request,
        "partials/pipeline_runs_table.html",
        {
            "user": user,
            "pipeline": pipeline,
            "runs": runs,
            "queue_positions": _get_queue_positions(db),
        },
    )

@router.get("/runs/{run_id}/download")
def download_run_result(
    run_id: int,
    db: DbSession,
    user: CurrentUser,
):
    run = db.get(PipelineRun, run_id)
    if not run or not run.result_file_path:
        raise HTTPException(status_code=404, detail="Файл результата не найден")
    _check_pipeline_access(run.pipeline, user)

    if not user.is_admin and run.started_by_id != user.id:
        raise HTTPException(status_code=403, detail="Нет доступа к чужому запуску")

    abs_path = Path(settings.STORAGE_ROOT) / run.result_file_path
    if not abs_path.exists():
        raise HTTPException(status_code=404, detail="Файл отсутствует на диске")

    return FileResponse(path=abs_path, filename=abs_path.name)