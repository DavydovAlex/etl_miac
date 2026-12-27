import re
from pathlib import Path
from typing import Any

import polars as pl
import psycopg

from app.core.config import settings
from app.modules.datasets.connectors import open_oracle_connection, open_postgres_connection
from app.modules.datasets.enums import DatasetKind, DbType
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.pipelines.enums import BindingSourceMode
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.params import (
    extract_bind_params,
    fetch_driver_rows,
    resolve_step_scalar_params,
    expand_in_clause_batch,
)
from app.modules.pipelines.services.runner.pg_storage import sanitize_col, stream_rows_to_pg_copy
from app.modules.pipelines.services.runner.step_python import execute_python_handler

def _execute_db_query(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    dataset: Dataset,
    version: DatasetVersion,
    params_values: dict[str, Any],
) -> int:
    if not version.connection or not version.sql_text:
        raise ValueError(f"У датасета '{dataset.title}' не задано подключение или SQL-запрос")

    scalar_params = resolve_step_scalar_params(step, version, params_values)
    row_inputs = [inp for inp in step.inputs if inp.source_mode == BindingSourceMode.FROM_STEP_ROWS]
    chunk_size = version.chunk_size or 50000
    is_oracle = version.connection.db_type == DbType.ORACLE
    sql_to_exec = version.sql_text if is_oracle else re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", version.sql_text)

    if version.connection.db_type not in (DbType.ORACLE, DbType.POSTGRES):
        raise ValueError(f"Неподдерживаемый тип БД: {version.connection.db_type}")

    conn_ctx = open_oracle_connection(version.connection) if is_oracle else open_postgres_connection(version.connection)

    if row_inputs:
        _, driver_rows = fetch_driver_rows(pg_conn, schema_name, step, row_inputs)
        if not driver_rows:
            empty_cols = [c.field_name for c in version.columns] or ["result"]
            return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, empty_cols, [], version.columns)

        driver_cfg = (step.config or {}).get("row_driver") or {}
        raw_batch_size = int(driver_cfg.get("batch_size") or 1)
        in_batch_size = min(raw_batch_size, 999) if is_oracle else raw_batch_size
        use_in_batch = in_batch_size > 1 and len(row_inputs) == 1
        batch_param_name = row_inputs[0].param_name if use_in_batch else ""

        with conn_ctx as ext_conn, ext_conn.cursor() as cur:
            if is_oracle:
                cur.arraysize = chunk_size
            cols: list[str] | None = None

            def row_iter():
                nonlocal cols
                if use_in_batch:
                    for offset in range(0, len(driver_rows), in_batch_size):
                        slice_rows = driver_rows[offset: offset + in_batch_size]
                        vals = [r[batch_param_name] for r in slice_rows if r.get(batch_param_name) is not None]
                        if not vals:
                            continue
                        expanded_sql, batch_binds = expand_in_clause_batch(
                            sql_to_exec, batch_param_name, vals, is_oracle=is_oracle, fixed_size=in_batch_size
                        )
                        base_binds = extract_bind_params(version.sql_text, scalar_params)
                        base_binds.pop(batch_param_name, None)
                        cur.execute(expanded_sql, {**base_binds, **batch_binds})
                        if cols is None:
                            cols = [d[0] if is_oracle else d.name for d in cur.description]
                        while batch := cur.fetchmany(chunk_size):
                            yield batch
                else:
                    for row_vars in driver_rows:
                        merged = {**scalar_params, **row_vars}
                        bind_vars = extract_bind_params(version.sql_text, merged)
                        cur.execute(sql_to_exec, bind_vars)
                        if cols is None:
                            cols = [d[0] if is_oracle else d.name for d in cur.description]
                        while batch := cur.fetchmany(chunk_size):
                            yield batch

            gen = row_iter()
            first_batch = next(gen, None)
            if cols is None:
                empty_cols = [c.field_name for c in version.columns] or ["result"]
                return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, empty_cols, [], version.columns)

            def combined():
                if first_batch:
                    yield first_batch
                yield from gen

            return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, cols, combined(), version.columns)

    bind_vars = extract_bind_params(version.sql_text, scalar_params)
    with conn_ctx as ext_conn, ext_conn.cursor() as cur:
        if is_oracle:
            cur.arraysize = chunk_size
        cur.execute(sql_to_exec, bind_vars)
        cols = [d[0] if is_oracle else d.name for d in cur.description]

        def batches():
            while rows := cur.fetchmany(chunk_size):
                yield rows

        return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, cols, batches(), version.columns)


def _execute_file_upload(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    dataset: Dataset,
    version: DatasetVersion,
    params_values: dict[str, Any],
) -> int:
    uploaded_path = params_values.get(f"__file_step_{step.step_order}") or params_values.get(f"__file_{dataset.code}")
    if not uploaded_path or not Path(uploaded_path).exists():
        raise ValueError(f"Не загружен файл для датасета '{dataset.title}'")

    p = Path(uploaded_path)
    ext = p.suffix.lower()
    allowed_ext = [e.strip().lower() for e in (version.allowed_extensions or ".xlsx,.xls,.csv").split(",") if e.strip()]
    if allowed_ext and ext not in allowed_ext:
        raise ValueError(f"Недопустимый формат файла '{ext}'. Разрешены: {', '.join(allowed_ext)}")

    if ext in (".xlsx", ".xls"):
        df = pl.read_excel(p, sheet_name=version.sheet_name or None, infer_schema_length=0)
    elif ext == ".csv":
        delim_cfg = version.csv_delimiter or "auto"
        if delim_cfg == "auto":
            sample = p.read_bytes()[:4096].decode("utf-8-sig", errors="ignore")
            sep = ";" if sample.count(";") > sample.count(",") else ","
        elif delim_cfg == "\\t":
            sep = "\t"
        else:
            sep = delim_cfg
        df = pl.read_csv(p, separator=sep, infer_schema_length=0, encoding="utf8-lossy")
    else:
        raise ValueError(f"Неподдерживаемый формат файла: {ext}")

    file_cols_list = list(df.columns)
    file_cols_map = {re.sub(r"\s+", " ", str(col).strip().lower()): col for col in file_cols_list}

    if version.columns:
        missing_required, select_exprs = [], []
        for c in version.columns:
            target_sql_name = c.field_name.strip().lower()
            matched = file_cols_map.get(target_sql_name)
            if not matched and c.source_column_name:
                matched = file_cols_map.get(re.sub(r"\s+", " ", c.source_column_name.strip().lower()))
            if not matched and c.column_index and 0 <= (c.column_index - 1) < len(file_cols_list):
                matched = file_cols_list[c.column_index - 1]

            if not matched:
                if c.is_required:
                    hint = c.source_column_name or (f"столбец #{c.column_index}" if c.column_index else c.field_name)
                    missing_required.append(f"{c.field_name} ({hint})")
                else:
                    select_exprs.append(pl.lit("").alias(target_sql_name))
            else:
                select_exprs.append(pl.col(matched).alias(target_sql_name))

        if missing_required:
            raise ValueError(f"В файле '{p.name}' отсутствуют обязательные колонки: {', '.join(missing_required)}")
        df = df.select(select_exprs)
    else:
        df = df.rename({col: sanitize_col(col, idx) for idx, col in enumerate(df.columns, start=1)})

    return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, df.columns, [df.rows()], version.columns)


def execute_dataset_step(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    params_values: dict[str, Any],
) -> int:
    dataset = step.dataset
    if not dataset:
        raise ValueError(f"У шага '{step.alias}' не выбран датасет")

    version = step.dataset_version or dataset.active_version
    if not version:
        raise ValueError(f"У датасета '{dataset.title}' отсутствует активная версия")

    if dataset.kind == DatasetKind.DB_QUERY:
        return _execute_db_query(pg_conn, schema_name, step, dataset, version, params_values)

    if dataset.kind == DatasetKind.DICTIONARY:
        if not version.file_path:
            raise ValueError(f"У версии справочника '{dataset.title}' не указан файл")
        df = pl.read_parquet(Path(settings.STORAGE_ROOT) / version.file_path)
        return stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, df.columns, [df.rows()], version.columns)

    if dataset.kind == DatasetKind.FILE_UPLOAD:
        return _execute_file_upload(pg_conn, schema_name, step, dataset, version, params_values)

    if dataset.kind == DatasetKind.PYTHON:
        if not version.handler_name:
            raise ValueError(f"У датасета '{dataset.title}' не указано имя Python-обработчика")
        scalar_params = resolve_step_scalar_params(step, version, params_values)
        return execute_python_handler(
            pg_conn, schema_name, step.alias, version.handler_name, scalar_params
        )

    raise ValueError(f"Тип датасета '{dataset.kind}' пока не поддерживается исполнителем")