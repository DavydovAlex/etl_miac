import json
import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.datasets.models import Dataset
from app.modules.pipelines.enums import BindingSourceMode, ExportFormat, StepType
from app.modules.pipelines.models import (
    Pipeline,
    PipelineExport,
    PipelineStep,
    PipelineVersion,
    StepInput,
)


class PipelineServiceError(ValueError):
    pass


def list_pipelines(db: Session, folder_id: int | None = None) -> list[Pipeline]:
    stmt = select(Pipeline).order_by(Pipeline.title)
    if folder_id is not None:
        stmt = stmt.where(Pipeline.folder_id == folder_id)
    return list(db.scalars(stmt).all())


def get_pipeline(db: Session, pipeline_id: int) -> Pipeline:
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline:
        raise LookupError("Пайплайн не найден")
    return pipeline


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


def _attach_step_inputs(step: PipelineStep, raw_inputs: list[dict[str, Any]]) -> None:
    for raw in raw_inputs:
        pname = re.sub(r"[^a-zA-Z0-9_]", "_", str(raw.get("param_name", "")).strip()).strip("_")
        if not pname:
            continue

        mode = raw.get("source_mode", BindingSourceMode.MANUAL)
        ref_order_raw = str(raw.get("ref_step_order", "")).strip()
        ref_order = int(ref_order_raw) if ref_order_raw.isdigit() else None

        step.inputs.append(
            StepInput(
                param_name=pname,
                source_mode=mode,
                label=str(raw.get("label", "")).strip() or pname,
                param_type=raw.get("param_type", "text"),
                is_required=bool(raw.get("is_required", True)),
                ref_step_order=ref_order,
                ref_param_name=str(raw.get("ref_param_name", "")).strip() or None,
                ref_table_alias=str(raw.get("ref_table_alias", "")).strip().lower() or None,
                ref_column_name=str(raw.get("ref_column_name", "")).strip().lower() or None,
            )
        )

def create_pipeline_version(
    db: Session,
    pipeline: Pipeline,
    user: User,
    steps_data: list[dict[str, Any]],
    exports_data: list[dict[str, Any]] | None = None,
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
        step_type = raw_step.get("step_type", StepType.DATASET)
        alias = re.sub(r"[^a-z0-9_]", "_", str(raw_step.get("alias", "")).strip().lower()).strip("_")
        if not alias:
            alias = f"t_step_{idx}"
        if alias in seen_aliases:
            raise PipelineServiceError(f"Дублирующийся алиас таблицы: {alias}")
        seen_aliases.add(alias)

        dataset_id: int | None = None
        dataset_version_id: int | None = None
        sql_text: str | None = None
        handler_name: str | None = None
        config: dict[str, Any] = raw_step.get("config") or {}

        if step_type == StepType.DATASET:
            raw_ds_id = raw_step.get("dataset_id") or raw_step.get("data_source_id")
            if not raw_ds_id:
                raise PipelineServiceError(f"В шаге #{idx} не выбран датасет")
            dataset_id = int(raw_ds_id)
            if raw_step.get("dataset_version_id"):
                dataset_version_id = int(raw_step["dataset_version_id"])

        elif step_type == StepType.SQL:
            sql_text = str(raw_step.get("sql_text", "")).strip()
            if not sql_text:
                raise PipelineServiceError(f"В шаге #{idx} не указан SQL-запрос")

        elif step_type == StepType.PYTHON:
            handler_name = str(raw_step.get("handler_name", "")).strip()
            if not handler_name:
                raise PipelineServiceError(f"В шаге #{idx} не указано имя Python-обработчика")
        elif step_type == StepType.DATAMART_WRITE:
            if not str(config.get("source_alias", "")).strip():
                raise PipelineServiceError(f"В шаге #{idx} не указана исходная таблица для записи в витрину")
            if not str(config.get("target_table", "")).strip():
                raise PipelineServiceError(f"В шаге #{idx} не указано имя таблицы в схеме datamarts")
        else:
            raise PipelineServiceError(f"Неизвестный тип шага: {step_type}")

        step = PipelineStep(
            version_id=version.id,
            step_order=idx,
            step_type=step_type,
            alias=alias,
            dataset_id=dataset_id,
            dataset_version_id=dataset_version_id,
            sql_text=sql_text,
            handler_name=handler_name,
            config=config,
        )
        _attach_step_inputs(step, raw_step.get("inputs") or [])
        db.add(step)
        created_steps.append(step)

    valid_exports = [e for e in (exports_data or []) if str(e.get("source_alias", "")).strip()]
    if valid_exports:
        for exp in valid_exports:
            raw_limit = str(exp.get("max_rows_per_file", "")).strip()
            parsed_limit = int(raw_limit) if raw_limit.isdigit() and int(raw_limit) > 0 else None
            db.add(
                PipelineExport(
                    version_id=version.id,
                    source_alias=str(exp["source_alias"]).strip().lower(),
                    file_format=exp.get("file_format", ExportFormat.XLSX),
                    filename_template=str(exp.get("filename_template", "")).strip() or pipeline.code,
                    sheet_name=str(exp.get("sheet_name", "")).strip() or None,
                    max_rows_per_file=parsed_limit,
                    csv_delimiter=str(exp.get("csv_delimiter") or ";").strip() or ";",
                )
            )
    elif created_steps:
        db.add(
            PipelineExport(
                version_id=version.id,
                source_alias=created_steps[-1].alias,
                file_format=ExportFormat.XLSX,
                filename_template=pipeline.code,
            )
        )

    db.flush()
    pipeline.active_version_id = version.id
    db.commit()
    db.refresh(version)
    return version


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
    clean_code = re.sub(r"[^a-z0-9_]", "_", code.strip().lower()).strip("_")
    if not clean_code:
        raise PipelineServiceError("Код пайплайна должен содержать латинские буквы или цифры")

    if db.scalar(select(Pipeline).where(Pipeline.code == clean_code)):
        raise PipelineServiceError("Пайплайн с таким кодом уже существует")

    try:
        steps_data = json.loads(steps_json or "[]")
        exports_data = json.loads(exports_json or "[]")
    except json.JSONDecodeError:
        raise PipelineServiceError("Ошибка разбора JSON шагов или правил экспорта")

    pipeline = Pipeline(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        folder_id=folder_id,
    )
    db.add(pipeline)
    db.flush()

    create_pipeline_version(db, pipeline, user, steps_data, exports_data=exports_data, comment=comment)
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
    pipeline.title = title.strip()
    pipeline.description = description.strip() or None
    pipeline.folder_id = folder_id

    try:
        steps_data = json.loads(steps_json or "[]")
        exports_data = json.loads(exports_json or "[]")
    except json.JSONDecodeError:
        raise PipelineServiceError("Ошибка разбора JSON шагов или правил экспорта")

    create_pipeline_version(db, pipeline, user, steps_data, exports_data=exports_data, comment=comment)
    return pipeline


def activate_version(db: Session, pipeline_id: int, version_id: int) -> None:
    pipeline = get_pipeline(db, pipeline_id)
    version = get_version(db, pipeline_id, version_id)
    pipeline.active_version_id = version.id
    db.commit()


def delete_pipeline(db: Session, pipeline_id: int) -> None:
    pipeline = get_pipeline(db, pipeline_id)
    db.delete(pipeline)
    db.commit()