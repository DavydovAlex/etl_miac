import io
import re
from pathlib import Path
from typing import Any

import polars as pl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.auth import User
from app.models.catalog import Dictionary, DictionaryVersion

def _get_dict_storage_dir() -> Path:
    path = Path(settings.STORAGE_ROOT) / "dictionaries"
    path.mkdir(parents=True, exist_ok=True)
    return path

def _sanitize_columns(columns: list[str]) -> list[str]:
    """Очищает имена колонок, убирает дубликаты и пустые заголовки"""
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
    """Приводит все колонки к строковому виду, чтобы не терялись ведущие нули (ИНН, коды)"""
    new_cols = _sanitize_columns(df.columns)
    df = df.rename(dict(zip(df.columns, new_cols)))
    return df.select([pl.col(c).cast(pl.String).fill_null("") for c in df.columns])

def _save_df_as_new_version(
    db: Session,
    dictionary: Dictionary,
    df: pl.DataFrame,
    user: User,
    comment: str | None = None,
    make_active: bool = True,
) -> DictionaryVersion:
    df = _normalize_dataframe(df)

    max_ver = db.scalar(
        select(func.max(DictionaryVersion.version_num)).where(
            DictionaryVersion.dictionary_id == dictionary.id
        )
    )
    next_ver = (max_ver or 0) + 1

    rel_path = f"dictionaries/dict_{dictionary.id}_v{next_ver}.parquet"
    abs_path = Path(settings.STORAGE_ROOT) / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)

    df.write_parquet(abs_path)

    columns_meta = [{"name": col, "type": "string"} for col in df.columns]
    version = DictionaryVersion(
        dictionary_id=dictionary.id,
        version_num=next_ver,
        file_path=rel_path,
        columns_meta=columns_meta,
        row_count=df.height,
        comment=comment.strip() if comment else None,
        created_by_id=user.id,
    )
    db.add(version)
    db.flush()  # получаем version.id до коммита

    if make_active or dictionary.active_version_id is None:
        dictionary.active_version_id = version.id

    db.commit()
    db.refresh(version)
    return version

def create_version_from_file(
    db: Session,
    dictionary: Dictionary,
    filename: str,
    file_bytes: bytes,
    user: User,
    comment: str | None = None,
) -> DictionaryVersion:
    ext = Path(filename).suffix.lower()
    buffer = io.BytesIO(file_bytes)

    if ext in (".xlsx", ".xls"):
        # infer_schema_length=0 заставляет fastexcel читать все ячейки как строки без потери ведущих нулей
        df = pl.read_excel(buffer, infer_schema_length=0)
    elif ext == ".csv":
        # Пробуем стандартный разделитель ; или ,
        sample = file_bytes[:4096].decode("utf-8-sig", errors="ignore")
        sep = ";" if sample.count(";") > sample.count(",") else ","
        df = pl.read_csv(buffer, separator=sep, infer_schema_length=0, encoding="utf8-lossy")
    else:
        raise ValueError("Поддерживаются только файлы .xlsx, .xls и .csv")

    if df.is_empty() and len(df.columns) == 0:
        raise ValueError("Загруженный файл пуст")

    return _save_df_as_new_version(db, dictionary, df, user, comment=comment)

def create_version_from_grid(
    db: Session,
    dictionary: Dictionary,
    headers: list[str],
    rows: list[list[str]],
    user: User,
    comment: str | None = None,
) -> DictionaryVersion:
    if not headers or not any(h.strip() for h in headers):
        raise ValueError("Укажите хотя бы один столбец")

    clean_headers = _sanitize_columns(headers)
    # Отфильтровываем полностью пустые строки
    valid_rows = [
        [str(cell) if cell is not None else "" for cell in r[: len(clean_headers)]]
        for r in rows
        if any(str(cell).strip() for cell in r)
    ]

    # Дополняем короткие строки пустыми значениями до ширины заголовков
    padded_rows = [
        r + [""] * (len(clean_headers) - len(r)) for r in valid_rows
    ]

    data_dict: dict[str, list[str]] = {
        col: [row[col_idx] for row in padded_rows]
        for col_idx, col in enumerate(clean_headers)
    }
    df = pl.DataFrame(data_dict, schema={c: pl.String for c in clean_headers})

    return _save_df_as_new_version(db, dictionary, df, user, comment=comment)

def read_version_preview(version: DictionaryVersion, limit: int = 100) -> dict[str, Any]:
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        return {"columns": [], "rows": [], "total": 0}

    df = pl.read_parquet(abs_path, n_rows=limit)
    return {
        "columns": df.columns,
        "rows": df.rows(),
        "total": version.row_count,
    }

def read_version_full_grid(version: DictionaryVersion, max_rows: int = 2000) -> dict[str, Any]:
    """Читает данные справочника для ручного редактирования в браузере"""
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        return {"columns": ["code", "name"], "rows": [["", ""]]}

    df = pl.read_parquet(abs_path, n_rows=max_rows)
    rows = [list(r) for r in df.rows()]
    if not rows:
        rows = [[""] * len(df.columns)]
    return {"columns": df.columns, "rows": rows}

def export_version_to_xlsx_bytes(version: DictionaryVersion) -> bytes:
    abs_path = Path(settings.STORAGE_ROOT) / version.file_path
    if not abs_path.exists():
        raise FileNotFoundError("Файл версии справочника не найден на диске")

    df = pl.read_parquet(abs_path)
    out = io.BytesIO()
    df.write_excel(out, autofit=True)
    return out.getvalue()