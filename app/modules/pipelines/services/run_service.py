from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.auth.enums import SystemPermission
from app.modules.auth.models import User
from app.modules.datasets.enums import DatasetKind
from app.modules.pipelines.enums import BindingSourceMode, RunStatus, StepType
from app.modules.pipelines.models import Pipeline, PipelineRun


class RunServiceError(ValueError):
    pass


def get_step_manual_groups(pipeline: Pipeline) -> list[dict[str, Any]]:
    """Собирает ручные параметры формы запуска из step.inputs или из dataset_version.params."""
    if not pipeline.active_version:
        return []

    groups: list[dict[str, Any]] = []
    for step in pipeline.active_version.steps:
        ds_ver = step.dataset_version or (step.dataset.active_version if step.dataset else None)
        step_title = step.dataset.title if step.dataset else f"Шаг #{step.step_order} ({step.alias})"
        fields: list[dict[str, Any]] = []

        if step.inputs:
            for inp in step.inputs:
                if inp.source_mode == BindingSourceMode.MANUAL:
                    fields.append({
                        "field_key": f"step_{step.step_order}__{inp.param_name}",
                        "param_name": inp.param_name,
                        "label": inp.label or inp.param_name,
                        "type": inp.param_type,
                        "required": inp.is_required,
                    })
        elif step.step_type == StepType.DATASET and ds_ver and ds_ver.params:
            for p in ds_ver.params:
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

    return groups


def get_file_upload_steps(pipeline: Pipeline) -> list[dict[str, Any]]:
    if not pipeline.active_version:
        return []

    result = []
    for step in pipeline.active_version.steps:
        ds = step.dataset
        ds_ver = step.dataset_version or (ds.active_version if ds else None)
        if step.step_type == StepType.DATASET and ds and ds.kind == DatasetKind.FILE_UPLOAD and ds_ver:
            result.append({
                "step_order": step.step_order,
                "alias": step.alias,
                "dataset_code": ds.code,
                "title": ds.title,
                "allowed_ext": ds_ver.allowed_extensions or ".xlsx, .csv",
                "fields": [
                    {
                        "name": c.field_name,
                        "source_name": c.source_column_name,
                        "col_idx": c.column_index,
                        "type": c.data_type,
                        "required": c.is_required,
                        "desc": c.description,
                    }
                    for c in ds_ver.columns
                ],
            })
    return result


def get_queue_positions(db: Session) -> dict[int, int]:
    """Возвращает {run_id: номер_в_очереди} для всех задач в статусе pending."""
    pending_ids = list(
        db.scalars(
            select(PipelineRun.id)
            .where(PipelineRun.status == RunStatus.PENDING)
            .order_by(PipelineRun.id.asc())
        ).all()
    )
    return {run_id: idx for idx, run_id in enumerate(pending_ids, start=1)}


def list_runs(
    db: Session,
    user_id: int | None = None,
    pipeline_id: int | None = None,
    status: str = "",
    limit: int = 100,
) -> list[PipelineRun]:
    query = select(PipelineRun)
    if user_id is not None:
        query = query.where(PipelineRun.started_by_id == user_id)
    if pipeline_id is not None:
        query = query.where(PipelineRun.pipeline_id == pipeline_id)
    if status:
        query = query.where(PipelineRun.status == status)
    return list(db.scalars(query.order_by(PipelineRun.id.desc()).limit(limit)).all())


def create_run(
    db: Session,
    pipeline: Pipeline,
    user: User,
    raw_params: dict[str, str],
    uploaded_files: dict[int, tuple[str, bytes]],
) -> PipelineRun:
    if not pipeline.active_version:
        raise RunServiceError("У пайплайна нет активной версии")

    params_values: dict[str, Any] = {}
    for group in get_step_manual_groups(pipeline):
        for fld in group["fields"]:
            fkey = fld["field_key"]
            val = raw_params.get(fkey, "").strip()
            if fld["required"] and not val:
                raise RunServiceError(f"Заполните обязательный параметр: {fld['label']}")
            params_values[fkey] = val

    input_dir = Path(settings.STORAGE_ROOT) / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)

    for fstep in get_file_upload_steps(pipeline):
        step_order = fstep["step_order"]
        file_tuple = uploaded_files.get(step_order)
        if not file_tuple or not file_tuple[0]:
            raise RunServiceError(f"Прикрепите файл для шага: {fstep['title']}")

        filename, content = file_tuple
        saved_path = input_dir / f"p{pipeline.id}_u{user.id}_s{step_order}_{filename}"
        saved_path.write_bytes(content)

        params_values[f"__file_step_{step_order}"] = str(saved_path)
        params_values[f"__file_{fstep['dataset_code']}"] = str(saved_path)

    run = PipelineRun(
        pipeline_id=pipeline.id,
        pipeline_version_id=pipeline.active_version.id,
        started_by_id=user.id,
        status=RunStatus.PENDING,
        params_values=params_values,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def cancel_run(db: Session, run_id: int, user: User) -> PipelineRun:
    run = db.get(PipelineRun, run_id)
    if not run:
        raise LookupError("Запуск не найден")

    can_cancel_any = user.has_perm(SystemPermission.RUN_CANCEL_ANY)
    if not can_cancel_any and run.started_by_id != user.id:
        raise PermissionError("Нет прав на отмену чужого запуска")

    if run.status != RunStatus.PENDING:
        raise RunServiceError("Отменить можно только задачу, ожидающую в очереди")

    run.status = RunStatus.CANCELLED
    db.commit()
    return run


def get_run_result_file(db: Session, run_id: int, user: User) -> Path:
    run = db.get(PipelineRun, run_id)
    if not run or not run.result_file_path:
        raise LookupError("Файл результата не найден")

    can_view_all = user.has_perm(SystemPermission.RUN_VIEW_ALL)
    if not can_view_all and run.started_by_id != user.id:
        raise PermissionError("Нет доступа к чужому запуску")

    abs_path = Path(settings.STORAGE_ROOT) / run.result_file_path
    if not abs_path.exists():
        raise LookupError("Файл отсутствует на диске")

    return abs_path