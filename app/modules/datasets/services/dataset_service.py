from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.repository import BaseRepository
from app.core.utils import slugify_code
from app.modules.datasets.enums import DatasetKind
from app.modules.datasets.models import Dataset, DatasetColumn, DatasetParam, DatasetVersion
from app.modules.datasets.schemas import (
    ColumnsListAdapter,
    DatasetColumnSchema,
    DatasetParamSchema,
    ParamsListAdapter,
)

class DatasetServiceError(ValueError):
    pass

dataset_repo = BaseRepository(Dataset, not_found_msg="Датасет не найден")

def list_datasets(db: Session, kind: DatasetKind | str | None = None) -> list[Dataset]:
    stmt = select(Dataset).order_by(Dataset.id.desc())
    if kind is not None:
        stmt = stmt.where(Dataset.kind == kind)
    return list(db.scalars(stmt).all())

def get_dataset(db: Session, dataset_id: int) -> Dataset:
    return dataset_repo.get_or_raise(db, dataset_id)

def _attach_columns_and_params(
    version: DatasetVersion,
    cols: list[DatasetColumnSchema],
    params: list[DatasetParamSchema],
) -> None:
    for idx, c in enumerate(cols, start=1):
        if not c.field_name:
            continue
        version.columns.append(
            DatasetColumn(
                field_name=c.field_name,
                source_column_name=c.source_column_name or None,
                column_index=c.column_index,
                data_type=c.data_type,
                is_required=c.is_required,
                description=c.description or None,
                sort_order=idx,
            )
        )

    for idx, p in enumerate(params, start=1):
        if not p.param_name:
            continue
        version.params.append(
            DatasetParam(
                param_name=p.param_name,
                param_type=p.param_type,
                default_label=p.default_label or p.param_name,
                is_required=p.is_required,
                sort_order=idx,
            )
        )

def _build_version(
    dataset: Dataset,
    version_num: int,
    created_by_id: int | None,
    comment: str | None,
    cols: list[DatasetColumnSchema],
    params: list[DatasetParamSchema],
    connection_id: int | None = None,
    sql_text: str = "",
    split_column: str = "",
    chunk_size: int = 50000,
    file_path: str | None = None,
    allowed_extensions: str = ".xlsx, .csv",
    sheet_name: str = "",
    csv_delimiter: str = "auto",
    row_count: int | None = None,
    handler_name: str = "",
) -> DatasetVersion:
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_num=version_num,
        comment=comment,
        created_by_id=created_by_id,
    )

    if dataset.kind == DatasetKind.DB_QUERY:
        clean_sql = sql_text.strip()
        if not clean_sql:
            raise DatasetServiceError("Укажите текст SQL-запроса")
        version.connection_id = connection_id
        version.sql_text = clean_sql
        version.split_column = split_column.strip() or None
        version.chunk_size = chunk_size

    elif dataset.kind in (DatasetKind.FILE_UPLOAD, DatasetKind.DICTIONARY):
        exts = ",".join(e.strip().lower() for e in allowed_extensions.split(",") if e.strip())
        version.file_path = file_path
        version.allowed_extensions = exts or ".xlsx,.csv"
        version.sheet_name = sheet_name.strip() or None
        version.csv_delimiter = csv_delimiter.strip() or "auto"
        version.row_count = row_count

    elif dataset.kind == DatasetKind.PYTHON:
        clean_handler = handler_name.strip()
        if not clean_handler:
            raise DatasetServiceError("Укажите имя обработчика (парсера)")
        version.handler_name = clean_handler
    else:
        raise DatasetServiceError("Неизвестный тип датасета")

    _attach_columns_and_params(version, cols, params)
    return version

def _parse_schema_json(fields_json: str, params_json: str) -> tuple[list[DatasetColumnSchema], list[DatasetParamSchema]]:
    try:
        cols = ColumnsListAdapter.validate_json(fields_json or "[]")
        params = ParamsListAdapter.validate_json(params_json or "[]")
        return cols, params
    except ValidationError as exc:
        raise DatasetServiceError("Ошибка разбора списка колонок или параметров") from exc

def create_dataset(
    db: Session,
    created_by_id: int,
    code: str,
    title: str,
    description: str,
    kind: str,
    folder_id: int | None = None,
    fields_json: str = "[]",
    params_json: str = "[]",
    **version_kwargs: Any,
) -> Dataset:
    try:
        clean_code = slugify_code(code, "Код датасета должен содержать латинские буквы или цифры")
    except ValueError as exc:
        raise DatasetServiceError(str(exc)) from exc

    if dataset_repo.exists_by_field(db, "code", clean_code):
        raise DatasetServiceError("Датасет с таким кодом уже существует")

    cols, params = _parse_schema_json(fields_json, params_json)

    dataset = Dataset(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        kind=kind,
        folder_id=folder_id,
    )
    db.add(dataset)
    db.flush()

    version = _build_version(
        dataset=dataset,
        version_num=1,
        created_by_id=created_by_id,
        comment="Первичная версия",
        cols=cols,
        params=params,
        **version_kwargs,
    )
    db.add(version)
    db.flush()

    dataset.active_version_id = version.id
    db.commit()
    db.refresh(dataset)
    return dataset

def create_new_dataset_version(
    db: Session,
    dataset_id: int,
    created_by_id: int,
    title: str,
    description: str,
    folder_id: int | None = None,
    comment: str | None = None,
    fields_json: str = "[]",
    params_json: str = "[]",
    **version_kwargs: Any,
) -> Dataset:
    dataset = get_dataset(db, dataset_id)
    cols, params = _parse_schema_json(fields_json, params_json)

    dataset.title = title.strip()
    dataset.description = description.strip() or None
    dataset.folder_id = folder_id

    next_ver_num = (dataset.active_version.version_num + 1) if dataset.active_version else 1
    version = _build_version(
        dataset=dataset,
        version_num=next_ver_num,
        created_by_id=created_by_id,
        comment=comment or f"Версия #{next_ver_num}",
        cols=cols,
        params=params,
        **version_kwargs,
    )
    db.add(version)
    db.flush()

    dataset.active_version_id = version.id
    db.commit()
    db.refresh(dataset)
    return dataset

def delete_dataset(db: Session, dataset_id: int) -> None:
    dataset_repo.delete_by_id(db, dataset_id)