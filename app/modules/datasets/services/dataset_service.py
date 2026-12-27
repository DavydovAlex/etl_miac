import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.datasets.enums import DatasetKind
from app.modules.datasets.models import Dataset, DatasetColumn, DatasetParam, DatasetVersion

class DatasetServiceError(ValueError):
    pass

def list_datasets(db: Session, kind: DatasetKind | str | None = None) -> list[Dataset]:
    stmt = select(Dataset).order_by(Dataset.id.desc())
    if kind is not None:
        stmt = stmt.where(Dataset.kind == kind)
    return list(db.scalars(stmt).all())

def get_dataset(db: Session, dataset_id: int) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise LookupError("Датасет не найден")
    return dataset

def _attach_columns_and_params(
    version: DatasetVersion,
    raw_fields: list[dict[str, Any]],
    raw_params: list[dict[str, Any]],
) -> None:
    for idx, f in enumerate(raw_fields, start=1):
        fname = re.sub(r"[^a-zA-Z0-9_]", "_", str(f.get("field_name", "")).strip().lower()).strip("_")
        if not fname:
            continue

        raw_idx = str(f.get("column_index", "")).strip()
        col_idx = int(raw_idx) if raw_idx.isdigit() and int(raw_idx) > 0 else None

        version.columns.append(
            DatasetColumn(
                field_name=fname,
                source_column_name=str(f.get("source_column_name", "")).strip() or None,
                column_index=col_idx,
                data_type=f.get("data_type", "string"),
                is_required=bool(f.get("is_required", True)),
                description=str(f.get("description", "")).strip() or None,
                sort_order=idx,
            )
        )

    for idx, p in enumerate(raw_params, start=1):
        pname = re.sub(r"[^a-zA-Z0-9_]", "_", str(p.get("param_name", "")).strip()).strip("_")
        if not pname:
            continue

        version.params.append(
            DatasetParam(
                param_name=pname,
                param_type=p.get("param_type", "text"),
                default_label=str(p.get("default_label", "")).strip() or pname,
                is_required=bool(p.get("is_required", True)),
                sort_order=idx,
            )
        )

def _build_version(
    dataset: Dataset,
    version_num: int,
    created_by_id: int | None,
    comment: str | None,
    raw_fields: list[dict[str, Any]],
    raw_params: list[dict[str, Any]],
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

    _attach_columns_and_params(version, raw_fields, raw_params)
    return version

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
    clean_code = re.sub(r"[^a-z0-9_]", "_", code.strip().lower()).strip("_")
    if not clean_code:
        raise DatasetServiceError("Код датасета должен содержать латинские буквы или цифры")
    if db.scalar(select(Dataset).where(Dataset.code == clean_code)):
        raise DatasetServiceError("Датасет с таким кодом уже существует")

    try:
        raw_fields = json.loads(fields_json or "[]")
        raw_params = json.loads(params_json or "[]")
    except json.JSONDecodeError:
        raise DatasetServiceError("Ошибка разбора списка полей или параметров")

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
        raw_fields=raw_fields,
        raw_params=raw_params,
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

    try:
        raw_fields = json.loads(fields_json or "[]")
        raw_params = json.loads(params_json or "[]")
    except json.JSONDecodeError:
        raise DatasetServiceError("Ошибка разбора списка полей или параметров")

    dataset.title = title.strip()
    dataset.description = description.strip() or None
    dataset.folder_id = folder_id

    next_ver_num = (dataset.active_version.version_num + 1) if dataset.active_version else 1
    version = _build_version(
        dataset=dataset,
        version_num=next_ver_num,
        created_by_id=created_by_id,
        comment=comment or f"Версия #{next_ver_num}",
        raw_fields=raw_fields,
        raw_params=raw_params,
        **version_kwargs,
    )
    db.add(version)
    db.flush()

    dataset.active_version_id = version.id
    db.commit()
    db.refresh(dataset)
    return dataset

def delete_dataset(db: Session, dataset_id: int) -> None:
    dataset = get_dataset(db, dataset_id)
    db.delete(dataset)
    db.commit()