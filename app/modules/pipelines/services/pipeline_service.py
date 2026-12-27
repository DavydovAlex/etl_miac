from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.repository import BaseRepository
from app.core.utils import sanitize_ident, slugify_code
from app.modules.auth.models import User
from app.modules.datasets.models import Dataset
from app.modules.pipelines.enums import StepType
from app.modules.pipelines.models import (
    Pipeline,
    PipelineExport,
    PipelineStep,
    PipelineVersion,
    StepInput,
)
from app.modules.pipelines.schemas import (
    ExportsListAdapter,
    PipelineExportSchema,
    PipelineStepSchema,
    StepsListAdapter,
)

class PipelineServiceError(ValueError):
    pass

pipeline_repo = BaseRepository(Pipeline, not_found_msg="Пайплайн не найден")

def list_pipelines(db: Session, folder_id: int | None = None) -> list[Pipeline]:
    stmt = select(Pipeline).order_by(Pipeline.title)
    if folder_id is not None:
        stmt = stmt.where(Pipeline.folder_id == folder_id)
    return list(db.scalars(stmt).all())

def get_pipeline(db: Session, pipeline_id: int) -> Pipeline:
    return pipeline_repo.get_or_raise(db, pipeline_id)

def get_version(db: Session, pipeline_id: int, version_id: int) -> PipelineVersion:
    version = db.get(PipelineVersion, version_id)
    if not version or version.pipeline_id != pipeline_id:
        raise LookupError("Версия пайплайна не найдена")
    return version

def build_datasets_params_map(datasets: list[Dataset]) -> dict[str, list[dict[str, Any]]]:
    """Карта: ID датасета -> список ожидаемых bind-переменных его активной версии."""
    result: dict[str, list[dict[str, Any]]] = {}
    for ds in datasets:
        ver = ds.active_version
        result[str(ds.id)] = [
            {
                "param_name": p.param_name,
                "param_type": p.param_type,
                "default_label": p.default_label or p.param_name,
                "is_required": p.is_required,
            }
            for p in (ver.params if ver else [])
        ]
    return result

def _create_version(
    db: Session,
    pipeline: Pipeline,
    user: User,
    steps_data: list[PipelineStepSchema],
    exports_data: list[PipelineExportSchema],
    comment: str | None = None,
) -> PipelineVersion:
    if not steps_data:
        raise PipelineServiceError("Добавьте хотя бы один шаг в пайплайн")

    max_ver = db.scalar(
        select(func.max(PipelineVersion.version_num)).where(
            PipelineVersion.pipeline_id == pipeline.id
        )
    )
    next_ver = (max_ver or 0) + 1

    version = PipelineVersion(
        pipeline_id=pipeline.id,
        version_num=next_ver,
        comment=comment.strip() if comment else None,
        created_by_id=user.id,
    )
    db.add(version)
    db.flush()

    seen_aliases: set[str] = set()
    created_steps: list[PipelineStep] = []

    for idx, raw_step in enumerate(steps_data, start=1):
        alias = sanitize_ident(raw_step.alias, fallback=f"t_step_{idx}")
        if alias in seen_aliases:
            raise PipelineServiceError(f"Дублирующийся алиас таблицы: {alias}")
        seen_aliases.add(alias)

        if raw_step.step_type == StepType.DATASET and not raw_step.dataset_id:
            raise PipelineServiceError(f"В шаге #{idx} не выбран датасет")
        if raw_step.step_type == StepType.SQL and not raw_step.sql_text:
            raise PipelineServiceError(f"В шаге #{idx} не указан SQL-запрос")
        if raw_step.step_type == StepType.PYTHON and not raw_step.handler_name:
            raise PipelineServiceError(f"В шаге #{idx} не указано имя Python-обработчика")
        if raw_step.step_type == StepType.DATAMART_WRITE:
            if not str(raw_step.config.get("source_alias", "")).strip():
                raise PipelineServiceError(f"В шаге #{idx} не указана исходная таблица для записи в витрину")
            if not str(raw_step.config.get("target_table", "")).strip():
                raise PipelineServiceError(f"В шаге #{idx} не указано имя таблицы в схеме datamarts")

        step = PipelineStep(
            version_id=version.id,
            step_order=idx,
            step_type=raw_step.step_type,
            alias=alias,
            dataset_id=raw_step.dataset_id if raw_step.step_type == StepType.DATASET else None,
            dataset_version_id=raw_step.dataset_version_id if raw_step.step_type == StepType.DATASET else None,
            sql_text=raw_step.sql_text if raw_step.step_type == StepType.SQL else None,
            handler_name=raw_step.handler_name if raw_step.step_type == StepType.PYTHON else None,
            config=raw_step.config,
        )

        for inp in raw_step.inputs:
            if not inp.param_name:
                continue
            step.inputs.append(
                StepInput(
                    param_name=inp.param_name,
                    source_mode=inp.source_mode,
                    label=inp.label or inp.param_name,
                    param_type=inp.param_type,
                    is_required=inp.is_required,
                    ref_step_order=inp.ref_step_order,
                    ref_param_name=inp.ref_param_name or None,
                    ref_table_alias=sanitize_ident(inp.ref_table_alias or "") or None,
                    ref_column_name=sanitize_ident(inp.ref_column_name or "") or None,
                )
            )

        db.add(step)
        created_steps.append(step)

    valid_exports = [e for e in exports_data if e.source_alias]
    if valid_exports:
        for exp in valid_exports:
            db.add(
                PipelineExport(
                    version_id=version.id,
                    source_alias=sanitize_ident(exp.source_alias),
                    file_format=exp.file_format,
                    filename_template=exp.filename_template or pipeline.code,
                    sheet_name=exp.sheet_name or None,
                    max_rows_per_file=exp.max_rows_per_file,
                    csv_delimiter=exp.csv_delimiter or ";",
                )
            )
    elif created_steps and not any(s.step_type == StepType.DATAMART_WRITE for s in created_steps):
        db.add(
            PipelineExport(
                version_id=version.id,
                source_alias=created_steps[-1].alias,
                filename_template=pipeline.code,
            )
        )

    db.flush()
    pipeline.active_version_id = version.id
    db.commit()
    db.refresh(version)
    return version

def _parse_pipeline_json(steps_json: str, exports_json: str) -> tuple[list[PipelineStepSchema], list[PipelineExportSchema]]:
    try:
        steps = StepsListAdapter.validate_json(steps_json or "[]")
        exports = ExportsListAdapter.validate_json(exports_json or "[]")
        return steps, exports
    except ValidationError as exc:
        raise PipelineServiceError("Ошибка разбора конфигурации шагов или правил экспорта") from exc

def create_pipeline(
    db: Session,
    user: User,
    code: str,
    title: str,
    description: str,
    folder_id: int | None,
    steps_json: str,
    exports_json: str,
    comment: str = "Первоначальная версия",
) -> Pipeline:
    try:
        clean_code = slugify_code(code, "Код пайплайна должен содержать латинские буквы или цифры")
    except ValueError as exc:
        raise PipelineServiceError(str(exc)) from exc

    if pipeline_repo.exists_by_field(db, "code", clean_code):
        raise PipelineServiceError("Пайплайн с таким кодом уже существует")

    steps, exports = _parse_pipeline_json(steps_json, exports_json)

    pipeline = Pipeline(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        folder_id=folder_id,
    )
    db.add(pipeline)
    db.flush()

    _create_version(db, pipeline, user, steps, exports, comment=comment)
    return pipeline

def save_new_version(
    db: Session,
    pipeline_id: int,
    user: User,
    title: str,
    description: str,
    folder_id: int | None,
    steps_json: str,
    exports_json: str,
    comment: str = "Обновление конфигурации",
) -> Pipeline:
    pipeline = get_pipeline(db, pipeline_id)
    steps, exports = _parse_pipeline_json(steps_json, exports_json)

    pipeline.title = title.strip()
    pipeline.description = description.strip() or None
    pipeline.folder_id = folder_id

    _create_version(db, pipeline, user, steps, exports, comment=comment)
    return pipeline

def activate_version(db: Session, pipeline_id: int, version_id: int) -> None:
    pipeline = get_pipeline(db, pipeline_id)
    version = get_version(db, pipeline_id, version_id)
    pipeline.active_version_id = version.id
    db.commit()

def delete_pipeline(db: Session, pipeline_id: int) -> None:
    pipeline_repo.delete_by_id(db, pipeline_id)