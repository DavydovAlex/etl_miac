import re
import zipfile
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import xlsxwriter

from app.core.config import settings
from app.modules.pipelines.enums import ExportFormat
from app.modules.pipelines.models import PipelineExport
from app.modules.pipelines.services.runner.pg_storage import read_pg_table_as_df

MAX_XLSX_ROWS_PER_SHEET = 999_999


def _split_df_for_xlsx_sheets(base_sheet: str, df: pl.DataFrame) -> list[tuple[str, pl.DataFrame]]:
    clean_base = (base_sheet or "Данные")[:31]
    if df.height <= MAX_XLSX_ROWS_PER_SHEET:
        return [(clean_base, df)]

    chunks: list[tuple[str, pl.DataFrame]] = []
    part_num = 1
    for offset in range(0, df.height, MAX_XLSX_ROWS_PER_SHEET):
        part_df = df.slice(offset, MAX_XLSX_ROWS_PER_SHEET)
        if part_num == 1:
            sheet_title = clean_base
        else:
            suffix = f"_{part_num}"
            sheet_title = f"{clean_base[: 31 - len(suffix)]}{suffix}"
        chunks.append((sheet_title, part_df))
        part_num += 1
    return chunks


def export_by_rules(
    pg_conn: psycopg.Connection,
    schema_name: str,
    exports: list[PipelineExport],
    params_values: dict[str, Any],
    run_id: int,
) -> tuple[str, int]:
    """Формирует один файл (.xlsx/.csv/.parquet), многолистовой Excel или .zip."""
    out_dir = Path(settings.STORAGE_ROOT) / "outputs" / f"run_{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    generated_files: list[Path] = []
    xlsx_sheets_map: dict[Path, list[tuple[str, pl.DataFrame]]] = {}
    total_rows = 0

    for exp in exports:
        df = read_pg_table_as_df(pg_conn, schema_name, exp.source_alias)
        total_rows += df.height

        raw_name = exp.filename_template
        for k, v in params_values.items():
            if not k.startswith("__"):
                raw_name = raw_name.replace(f"{{{k}}}", str(v))
                if "__" in k:
                    short_k = k.split("__", 1)[1]
                    raw_name = raw_name.replace(f"{{{short_k}}}", str(v))
        safe_name = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_-]", "_", raw_name).strip("_") or f"report_{run_id}"

        fmt = exp.file_format
        if fmt == ExportFormat.CSV:
            sep = "\t" if exp.csv_delimiter == "\\t" else (exp.csv_delimiter or ";")
            limit = exp.max_rows_per_file
            if limit and limit > 0 and df.height > limit:
                for part_idx, offset in enumerate(range(0, df.height, limit), start=1):
                    part_path = out_dir / f"{safe_name}_part{part_idx}.csv"
                    df.slice(offset, limit).write_csv(part_path, separator=sep)
                    generated_files.append(part_path)
            else:
                file_path = out_dir / f"{safe_name}.csv"
                df.write_csv(file_path, separator=sep)
                if file_path not in generated_files:
                    generated_files.append(file_path)
        elif fmt == ExportFormat.PARQUET:
            file_path = out_dir / f"{safe_name}.parquet"
            df.write_parquet(file_path)
            if file_path not in generated_files:
                generated_files.append(file_path)
        else:
            file_path = out_dir / f"{safe_name}.xlsx"
            sheet_chunks = _split_df_for_xlsx_sheets(exp.sheet_name or "Данные", df)
            xlsx_sheets_map.setdefault(file_path, []).extend(sheet_chunks)
            if file_path not in generated_files:
                generated_files.append(file_path)

    for xlsx_path, sheets in xlsx_sheets_map.items():
        if len(sheets) == 1:
            sheet_name, df = sheets[0]
            df.write_excel(xlsx_path, worksheet=sheet_name, autofit=True)
        else:
            with xlsxwriter.Workbook(xlsx_path) as wb:
                used_names: set[str] = set()
                for idx, (raw_sheet, df) in enumerate(sheets, start=1):
                    s_name = raw_sheet
                    if s_name in used_names:
                        suffix = f"_{idx}"
                        s_name = f"{raw_sheet[: 31 - len(suffix)]}{suffix}"
                    used_names.add(s_name)
                    df.write_excel(wb, worksheet=s_name, autofit=True)

    if len(generated_files) == 1:
        rel_path = str(generated_files[0].relative_to(settings.STORAGE_ROOT)).replace("\\", "/")
        return rel_path, total_rows

    zip_path = Path(settings.STORAGE_ROOT) / "outputs" / f"run_{run_id}_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in generated_files:
            zf.write(f, arcname=f.name)
    return f"outputs/run_{run_id}_bundle.zip", total_rows