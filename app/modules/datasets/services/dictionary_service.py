import io
import re
from pathlib import Path
from typing import Any

import polars as pl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.auth.models import User
from app.modules.datasets.enums import ColumnDataType, DatasetKind
from app.modules.datasets.models import Dataset, DatasetColumn, DatasetVersion
from pydantic import ValidationError
from app.core.utils import slugify_code
from app.modules.datasets.schemas import DictionaryGridSchema

class DictionaryServiceError(ValueError):
    pass

def list_dictionaries(db: Session, folder_id: int | None = None) -> list[Dataset]:
    stmt = (
        select(Dataset)
        .where(Dataset.kind == DatasetKind.DICTIONARY)
        .order_by(Dataset.title)
    )
    if folder_id is not None:
        stmt = stmt.where(Dataset.folder_id == folder_id)
    return list(db.scalars(stmt).all())

def get_dictionary(db: Session, dataset_id: int) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if not dataset or dataset.kind != DatasetKind.DICTIONARY:
        raise LookupError("Справочник не найден")
    return dataset

def get_version(db: Session, dataset_id: int, version_id: int) -> DatasetVersion:
    version = db.get(DatasetVersion, version_id)
    if not version or version.dataset_id != dataset_id:
        raise LookupError("Версия справочника не найдена")
    return version

def create_dictionary_shell(
    db: Session,
    code: str,
    title: str,
    description: str = "",
    folder_id: int | None = None,
) -> Dataset:
    try:
        clean_code = slugify_code(code, "Код справочника должен содержать латинские буквы или цифры")
    except ValueError as exc:
        raise DictionaryServiceError(str(exc)) from exc

    if db.scalar(select(Dataset).where(Dataset.code == clean_code)):
        raise DictionaryServiceError("Датасет или справочник с таким кодом уже существует")

    dataset = Dataset(
        code=clean_code,
        title=title.strip(),
        description=description.strip() or None,
        kind=DatasetKind.DICTIONARY,
        folder_id=folder_id,
    )
    db.add(dataset)
    db.flush()
    return dataset


def create_version_from_grid_json(
    db: Session,
    dataset: Dataset,
    grid_json: str,
    user: User,
    comment: str | None = None,
) -> DatasetVersion:
    try:
        grid = DictionaryGridSchema.model_validate_json(grid_json or "{}")
    except ValidationError as exc:
        raise DictionaryServiceError("Некорректные данные таблицы") from exc

    return create_version_from_grid(db, dataset, grid.headers, grid.rows, user, comment=comment)


def _sanitize_columns(columns: list[str]) -> list[str]:
    """Очищает имена колонок, убирает дубликаты и пустые заголовки."""
    seen: dict[str, int] = {}
    cleaned: list[str] = []
    for idx, col in enumerate(columns):
        base = re.sub(r"\s+", "_", str(col).strip()) or f"col_{idx + 1}"
        if base in seen:
            seen[base] += 1
            base = f"{base}_{seen[base]}"
        else:
            seen[base] = 0
        cleaned.append(base)
    return cleaned

def _normalize_dataframe(df: pl.DataFrame) -> pl.DataFrame:
    """Приводит все колонки к строковому виду, чтобы не терялись ведущие нули."""
    new_cols = _sanitize_columns(df.columns)
    df = df.rename(dict(zip(df.columns, new_cols)))
    return df.select([pl.col(c).cast(pl.String).fill_null("") for c in df.columns])

def _save_df_as_new_version(
    db: Session,
    dataset: Dataset,
    df: pl.DataFrame,
    user: User,
    comment: str | None = None,
    make_active: bool = True,
) -> DatasetVersion:
    df = _normalize_dataframe(df)

    max_ver = db.scalar(
        select(func.max(DatasetVersion.version_num)).where(
            DatasetVersion.dataset_id == dataset.id
        )
    )
    next_ver = (max_ver or 0) + 1

    rel_path = f"dictionaries/dict_{dataset.id}_v{next_ver}.parquet"
    abs_path = Path(settings.STORAGE_ROOT) / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)

    df.write_parquet(abs_path)

    version = DatasetVersion(
        dataset_id=dataset.id,
        version_num=next_ver,
        file_path=rel_path,
        row_count=df.height,
        comment=comment.strip() if comment else None,
        created_by_id=user.id,
    )
    for idx, col_name in enumerate(df.columns, start=1):
        version.columns.append(
            DatasetColumn(
                field_name=col_name.lower(),
                source_column_name=col_name,
                column_index=idx,
                data_type=ColumnDataType.STRING,
                is_required=False,
                sort_order=idx,
            )
        )

    db.add(version)
    db.flush()

    if make_active or dataset.active_version_id is None:
        dataset.active_version_id = version.id

    db.commit()
    db.refresh(version)
    return version

def create_version_from_file(
    db: Session,
    dataset: Dataset,
    filename: str,
    file_bytes: bytes,
    user: User,
    comment: str | None = None,
) -> DatasetVersion:
    ext = Path(filename).suffix.lower()
    buffer = io.BytesIO(file_bytes)

    if ext in (".xlsx", ".xls"):
        df = pl.read_excel(buffer, infer_schema_length=0)
    elif ext == ".csv":
        sample = file_bytes[:4096].decode("utf-8-sig", errors="ignore")
        sep = ";" if sample.count(";") > sample.count(",") else ","
        df = pl.read_csv(buffer, separator=sep, infer_schema_length=0, encoding="utf8-lossy")
    else:
        raise DictionaryServiceError("Поддерживаются только файлы .xlsx, .xls и .csv")

    if df.is_empty() and len(df.columns) == 0:
        raise DictionaryServiceError("Загруженный файл пуст")

    return _save_df_as_new_version(db, dataset, df, user, comment=comment)

def create_version_from_grid(
    db: Session,
    dataset: Dataset,
    headers: list[str],
    rows: list[list[str]],
    user: User,
    comment: str | None = None,
) -> DatasetVersion:
    if not headers or not any(h.strip() for h in headers):
        raise DictionaryServiceError("Укажите хотя бы один столбец")

    clean_headers = _sanitize_columns(headers)
    valid_rows = [
        [str(cell) if cell is not None else "" for cell in r[: len(clean_headers)]]
        for r in rows
        if any(str(cell).strip() for cell in r)
    ]
    padded_rows = [r + [""] * (len(clean_headers) - len(r)) for r in valid_rows]

    data_dict: dict[str, list[str]] = {
        col: [row[col_idx] for row in padded_rows]
        for col_idx, col in enumerate(clean_headers)
    }
    df = pl.DataFrame(data_dict, schema={c: pl.String for c in clean_headers})

    return _save_df_as_new_version(db, dataset, df, user, comment=comment)

def activate_version(db: Session, dataset_id: int, version_id: int) -> None:
    dataset = get_dictionary(db, dataset_id)
    version = get_version(db, dataset_id, version_id)
    dataset.active_version_id = version.id
    db.commit()

def read_version_preview(version: DatasetVersion, limit: int = 100) -> dict[str, Any]:
    if not version.file_path:
        return {"columns": [], "rows": [], "total": 0}
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        return {"columns": [], "rows": [], "total": 0}

    df = pl.read_parquet(abs_path, n_rows=limit)
    return {
        "columns": df.columns,
        "rows": df.rows(),
        "total": version.row_count or 0,
    }

def read_version_full_grid(version: DatasetVersion, max_rows: int = 2000) -> dict[str, Any]:
    """Читает данные справочника для ручного редактирования в браузере."""
    if not version.file_path:
        return {"columns": ["code", "name"], "rows": [["", ""]]}
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        return {"columns": ["code", "name"], "rows": [["", ""]]}

    df = pl.read_parquet(abs_path, n_rows=max_rows)
    rows = [list(r) for r in df.rows()]
    if not rows:
        rows = [[""] * len(df.columns)]
    return {"columns": df.columns, "rows": rows}

def export_version_to_xlsx_bytes(version: DatasetVersion) -> bytes:
    if not version.file_path:
        raise FileNotFoundError("Путь к файлу версии не указан")
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        raise FileNotFoundError("Файл версии справочника не найден на диске")

    df = pl.read_parquet(abs_path)
    out = io.BytesIO()
    df.write_excel(out, autofit=True)
    return out.getvalue()

def update_dictionary_meta(
    db: Session,
    dataset_id: int,
    title: str,
    description: str = "",
    folder_id: int | None = None,
) -> None:
    dataset = get_dictionary(db, dataset_id)
    dataset.title = title.strip()
    dataset.description = description.strip() or None
    dataset.folder_id = folder_id
    db.commit()