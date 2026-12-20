import io
import re
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import xlsxwriter

from app.config import settings
from app.connectors.oracle import open_oracle_connection
from app.database import session_maker
from app.enums import BindingSourceMode, DbType, ExportFormat, FieldDataType, SourceType, StepType
from app.models.pipelines import PipelineExport, PipelineRun, PipelineStep
from app.models.sources import DataSource, DataSourceField
from app.security import decrypt_secret

MAX_XLSX_ROWS_PER_SHEET = 999_999

PG_TYPE_MAP: dict[str, str] = {
    FieldDataType.STRING: "TEXT",
    FieldDataType.INT: "BIGINT",
    FieldDataType.FLOAT: "NUMERIC",
    FieldDataType.DATE: "DATE",
    FieldDataType.DATETIME: "TIMESTAMP",
    FieldDataType.BOOL: "BOOLEAN",
}


def _sanitize_col(name: str, idx: int) -> str:
    clean = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_]", "_", str(name).strip().lower()).strip("_")
    return clean or f"col_{idx}"


def _has_row_num(cur: psycopg.Cursor, schema_name: str, table_name: str) -> bool:
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s AND column_name = '__row_num'
        """,
        (schema_name, table_name),
    )
    return cur.fetchone() is not None

def _stream_rows_to_pg_copy(
    pg_conn: psycopg.Connection,
    schema_name: str,
    table_name: str,
    columns: list[str],
    rows_iter: Any,
    schema_fields: list[DataSourceField] | None = None,
) -> int:
    """Создает таблицу в схеме run_{id} со счетчиком __row_num и заливает поток через COPY"""
    field_types = {f.field_name.lower(): f.data_type for f in (schema_fields or [])}

    safe_cols: list[str] = []
    col_defs: list[str] = []
    seen: set[str] = set()

    for i, c in enumerate(columns, start=1):
        col = _sanitize_col(c, i)
        if col == "__row_num":
            continue
        if col in seen:
            col = f"{col}_{i}"
        seen.add(col)
        safe_cols.append(col)

        dtype_key = field_types.get(col, FieldDataType.STRING)
        pg_type = PG_TYPE_MAP.get(dtype_key, "TEXT")
        col_defs.append(f'"{col}" {pg_type}')

    cols_ddl = '"__row_num" BIGSERIAL, ' + ", ".join(col_defs)
    with pg_conn.cursor() as cur:
        cur.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{table_name}"')
        cur.execute(f'CREATE TABLE "{schema_name}"."{table_name}" ({cols_ddl})')

        total = 0
        copy_sql = f'COPY "{schema_name}"."{table_name}" ({", ".join(f"\"{c}\"" for c in safe_cols)}) FROM STDIN'
        with cur.copy(copy_sql) as copy:
            for batch in rows_iter:
                for row in batch:
                    formatted_row = []
                    for col_name, val in zip(safe_cols, row):
                        if val is None or (str(val).strip() == "" and field_types.get(col_name, "string") != "string"):
                            formatted_row.append(None)
                        else:
                            formatted_row.append(str(val))
                    copy.write_row(formatted_row)
                    total += 1
    pg_conn.commit()
    return total


def _format_step_param(val: Any, param_type: str) -> Any:
    """Конвертирует дату из YYYY-MM-DD в DD.MM.YYYY для совместимости с to_date(:param, 'dd.mm.yyyy')"""
    if val is None or val == "":
        return val
    if param_type == "date" and isinstance(val, str):
        clean = val.strip()[:10]
        try:
            return date.fromisoformat(clean).strftime("%d.%m.%Y")
        except ValueError:
            return val
    return val


def _resolve_step_scalar_params(step: PipelineStep, params_values: dict[str, Any]) -> dict[str, Any]:
    """Собирает скалярные bind-переменные для шага с учетом их типов (date -> DD.MM.YYYY)"""
    type_map: dict[str, str] = {}
    if step.data_source and step.data_source.params:
        for p in step.data_source.params:
            type_map[p.param_name] = p.param_type
    for b in step.bindings:
        type_map[b.param_name] = b.param_type

    resolved: dict[str, Any] = {
        k: _format_step_param(v, type_map.get(k, "text"))
        for k, v in params_values.items()
        if not k.startswith("__") and "__" not in k
    }

    prefix = f"step_{step.step_order}__"
    for k, v in params_values.items():
        if k.startswith(prefix):
            pname = k[len(prefix):]
            resolved[pname] = _format_step_param(v, type_map.get(pname, "text"))

    for b in step.bindings:
        if b.source_mode == BindingSourceMode.MANUAL:
            step_key = f"step_{step.step_order}__{b.param_name}"
            raw_val = params_values.get(step_key, params_values.get(b.param_name))
            if raw_val is not None:
                resolved[b.param_name] = _format_step_param(raw_val, b.param_type)

        elif b.source_mode == BindingSourceMode.FROM_STEP_PARAM and b.ref_step_order and b.ref_param_name:
            ref_key = f"step_{b.ref_step_order}__{b.ref_param_name}"
            raw_val = params_values.get(ref_key, params_values.get(b.ref_param_name))
            if raw_val is not None:
                resolved[b.param_name] = _format_step_param(raw_val, b.param_type)

    return resolved


def _extract_bind_params(sql_text: str, scalar_params: dict[str, Any]) -> dict[str, Any]:
    used_names = set(re.findall(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", sql_text))
    return {k: v for k, v in scalar_params.items() if k in used_names}

def _fetch_driver_rows(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    row_bindings: list[Any],
) -> tuple[str, list[dict[str, Any]]]:
    """Читает строки из таблицы предыдущего шага с сохранением порядка (__row_num)"""
    driver_cfg = step.config.get("row_driver") or {}
    source_alias = driver_cfg.get("source_alias") or row_bindings[0].ref_table_alias
    deduplicate = bool(driver_cfg.get("deduplicate", False))

    if not source_alias:
        raise ValueError(f"В шаге '{step.alias}' не указана таблица предыдущего шага для построчной обработки")

    col_mappings = [
        (b.param_name, b.ref_column_name.strip().lower())
        for b in row_bindings
        if b.ref_column_name
    ]
    if not col_mappings:
        raise ValueError(f"В шаге '{step.alias}' не указаны колонки для построчной привязки")

    unique_src_cols = list(dict.fromkeys(src_col for _, src_col in col_mappings))
    cols_sql = ", ".join(f'"{c}"' for c in unique_src_cols)

    with pg_conn.cursor() as cur:
        has_num = _has_row_num(cur, schema_name, source_alias)
        if deduplicate:
            if has_num:
                query = f"""
                    SELECT {cols_sql} FROM (
                        SELECT DISTINCT ON ({cols_sql}) {cols_sql}, "__row_num"
                        FROM "{schema_name}"."{source_alias}"
                        ORDER BY {cols_sql}, "__row_num" ASC
                    ) sub
                    ORDER BY "__row_num" ASC
                """
            else:
                query = f'SELECT DISTINCT {cols_sql} FROM "{schema_name}"."{source_alias}"'
        else:
            order_clause = 'ORDER BY "__row_num" ASC' if has_num else ""
            query = f'SELECT {cols_sql} FROM "{schema_name}"."{source_alias}" {order_clause}'

        cur.execute(query)
        raw_rows = cur.fetchall()

    col_idx_map = {col_name: idx for idx, col_name in enumerate(unique_src_cols)}
    bind_dicts: list[dict[str, Any]] = []
    for r in raw_rows:
        row_dict = {
            param_name: r[col_idx_map[src_col]]
            for param_name, src_col in col_mappings
        }
        bind_dicts.append(row_dict)

    return source_alias, bind_dicts


def _execute_db_query_source(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    source: DataSource,
    params_values: dict[str, Any],
) -> int:
    if not source.connection or not source.sql_text:
        raise ValueError(f"У источника '{source.title}' не задано подключение или SQL-запрос")

    scalar_params = _resolve_step_scalar_params(step, params_values)
    row_bindings = [b for b in step.bindings if b.source_mode == BindingSourceMode.FROM_STEP_ROWS]
    chunk_size = int(source.config.get("chunk_size") or 50000)

    # Ветка 1: Построчная обработка по строкам предыдущего шага
    if row_bindings:
        _, driver_rows = _fetch_driver_rows(pg_conn, schema_name, step, row_bindings)
        if not driver_rows:
            empty_cols = [f.field_name for f in source.fields] or ["result"]
            return _stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, empty_cols, [], source.fields)

        if source.connection.db_type == DbType.ORACLE:
            with open_oracle_connection(source.connection) as ora_conn:
                with ora_conn.cursor() as cur:
                    cur.arraysize = chunk_size
                    cols: list[str] | None = None

                    def ora_row_iter():
                        nonlocal cols
                        for row_vars in driver_rows:
                            merged_vars = {**scalar_params, **row_vars}
                            bind_vars = _extract_bind_params(source.sql_text, merged_vars)
                            cur.execute(source.sql_text, bind_vars)
                            if cols is None:
                                cols = [desc[0] for desc in cur.description]
                            while True:
                                batch = cur.fetchmany(chunk_size)
                                if not batch:
                                    break
                                yield batch

                    gen = ora_row_iter()
                    first_batch = next(gen, None)
                    if cols is None:
                        empty_cols = [f.field_name for f in source.fields] or ["result"]
                        return _stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, empty_cols, [], source.fields)

                    def combined_batches():
                        if first_batch:
                            yield first_batch
                        yield from gen

                    return _stream_rows_to_pg_copy(
                        pg_conn, schema_name, step.alias, cols, combined_batches(), source.fields
                    )

        elif source.connection.db_type == DbType.POSTGRES:
            pwd = decrypt_secret(source.connection.encrypted_password)
            dsn = f"postgresql://{source.connection.username}:{pwd}@{source.connection.host}:{source.connection.port}/{source.connection.service_name}"
            pg_sql = re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", source.sql_text)
            with psycopg.connect(dsn) as ext_pg:
                with ext_pg.cursor() as cur:
                    cols = None

                    def pg_row_iter():
                        nonlocal cols
                        for row_vars in driver_rows:
                            merged_vars = {**scalar_params, **row_vars}
                            bind_vars = _extract_bind_params(source.sql_text, merged_vars)
                            cur.execute(pg_sql, bind_vars)
                            if cols is None:
                                cols = [desc.name for desc in cur.description]
                            while True:
                                batch = cur.fetchmany(chunk_size)
                                if not batch:
                                    break
                                yield batch

                    gen = pg_row_iter()
                    first_batch = next(gen, None)
                    if cols is None:
                        empty_cols = [f.field_name for f in source.fields] or ["result"]
                        return _stream_rows_to_pg_copy(pg_conn, schema_name, step.alias, empty_cols, [], source.fields)

                    def combined_batches():
                        if first_batch:
                            yield first_batch
                        yield from gen

                    return _stream_rows_to_pg_copy(
                        pg_conn, schema_name, step.alias, cols, combined_batches(), source.fields
                    )

    # Ветка 2: Обычный одиночный запрос к БД
    bind_vars = _extract_bind_params(source.sql_text, scalar_params)
    if source.connection.db_type == DbType.ORACLE:
        with open_oracle_connection(source.connection) as ora_conn:
            with ora_conn.cursor() as cur:
                cur.arraysize = chunk_size
                cur.execute(source.sql_text, bind_vars)
                cols = [desc[0] for desc in cur.description]

                def ora_batches():
                    while True:
                        rows = cur.fetchmany(chunk_size)
                        if not rows:
                            break
                        yield rows

                return _stream_rows_to_pg_copy(
                    pg_conn, schema_name, step.alias, cols, ora_batches(), source.fields
                )

    elif source.connection.db_type == DbType.POSTGRES:
        pwd = decrypt_secret(source.connection.encrypted_password)
        dsn = f"postgresql://{source.connection.username}:{pwd}@{source.connection.host}:{source.connection.port}/{source.connection.service_name}"
        pg_sql = re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", source.sql_text)
        with psycopg.connect(dsn) as ext_pg:
            with ext_pg.cursor() as cur:
                cur.execute(pg_sql, bind_vars)
                cols = [desc.name for desc in cur.description]

                def pg_batches():
                    while True:
                        rows = cur.fetchmany(chunk_size)
                        if not rows:
                            break
                        yield rows

                return _stream_rows_to_pg_copy(
                    pg_conn, schema_name, step.alias, cols, pg_batches(), source.fields
                )

    raise ValueError(f"Неподдерживаемый тип БД: {source.connection.db_type}")
def _execute_source_step(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    params_values: dict[str, Any],
) -> int:
    source: DataSource | None = step.data_source
    if not source:
        raise ValueError(f"У шага '{step.alias}' не найден источник данных")

    if source.source_type == SourceType.DB_QUERY:
        return _execute_db_query_source(pg_conn, schema_name, step, source, params_values)

    elif source.source_type == SourceType.DICTIONARY:
        version = source.fixed_version or (source.dictionary.active_version if source.dictionary else None)
        if not version:
            raise ValueError(f"У справочника '{source.title}' нет активной версии")
        parquet_path = Path(settings.STORAGE_ROOT) / version.file_path
        df = pl.read_parquet(parquet_path)
        return _stream_rows_to_pg_copy(
            pg_conn, schema_name, step.alias, df.columns, [df.rows()], source.fields
        )

    elif source.source_type == SourceType.FILE_UPLOAD:
        uploaded_path = params_values.get(f"__file_step_{step.step_order}") or params_values.get(f"__file_{source.code}")
        if not uploaded_path or not Path(uploaded_path).exists():
            raise ValueError(f"Не загружен файл для источника '{source.title}'")

        p = Path(uploaded_path)
        ext = p.suffix.lower()
        allowed_ext = [e.lower() for e in source.config.get("allowed_ext", [".xlsx", ".xls", ".csv"])]
        if allowed_ext and ext not in allowed_ext:
            raise ValueError(f"Недопустимый формат файла '{ext}'. Разрешены: {', '.join(allowed_ext)}")

        if ext in (".xlsx", ".xls"):
            sheet = source.config.get("sheet_name") or None
            df = pl.read_excel(p, sheet_name=sheet, infer_schema_length=0)
        elif ext == ".csv":
            delim_cfg = source.config.get("csv_delimiter", "auto")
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
        file_cols_map = {
            re.sub(r"\s+", " ", str(col).strip().lower()): col
            for col in file_cols_list
        }

        if source.fields:
            missing_required = []
            select_exprs = []

            for f in source.fields:
                target_sql_name = f.field_name.strip().lower()
                matched_real_col = file_cols_map.get(target_sql_name)

                if not matched_real_col and f.source_column_name:
                    expected_norm = re.sub(r"\s+", " ", f.source_column_name.strip().lower())
                    matched_real_col = file_cols_map.get(expected_norm)

                if not matched_real_col and f.column_index:
                    idx_zero = f.column_index - 1
                    if 0 <= idx_zero < len(file_cols_list):
                        matched_real_col = file_cols_list[idx_zero]

                if not matched_real_col:
                    if f.is_required:
                        hint = f.source_column_name or (f"столбец #{f.column_index}" if f.column_index else f.field_name)
                        missing_required.append(f"{f.field_name} ({hint})")
                    else:
                        select_exprs.append(pl.lit("").alias(target_sql_name))
                else:
                    select_exprs.append(pl.col(matched_real_col).alias(target_sql_name))

            if missing_required:
                raise ValueError(
                    f"В загруженном файле '{p.name}' отсутствуют обязательные колонки: {', '.join(missing_required)}"
                )

            df = df.select(select_exprs)
        else:
            norm_map = {col: _sanitize_col(col, idx) for idx, col in enumerate(df.columns, start=1)}
            df = df.rename(norm_map)

        return _stream_rows_to_pg_copy(
            pg_conn, schema_name, step.alias, df.columns, [df.rows()], source.fields
        )

    raise ValueError(f"Тип источника '{source.source_type}' пока не поддерживается исполнителем")


def _execute_sql_step(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    params_values: dict[str, Any],
) -> int:
    if not step.sql_text:
        raise ValueError(f"Пустой SQL-запрос в шаге '{step.alias}'")

    scalar_params = _resolve_step_scalar_params(step, params_values)
    row_bindings = [b for b in step.bindings if b.source_mode == BindingSourceMode.FROM_STEP_ROWS]
    pg_sql = re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", step.sql_text)

    if row_bindings:
        _, driver_rows = _fetch_driver_rows(pg_conn, schema_name, step, row_bindings)
        with pg_conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema_name}", public')
            cur.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{step.alias}"')
            table_created = False
            for row_vars in driver_rows:
                merged_vars = {**scalar_params, **row_vars}
                bind_vars = _extract_bind_params(step.sql_text, merged_vars)
                if not table_created:
                    cur.execute(f'CREATE TABLE "{schema_name}"."{step.alias}" AS {pg_sql}', bind_vars)
                    table_created = True
                else:
                    cur.execute(f'INSERT INTO "{schema_name}"."{step.alias}" {pg_sql}', bind_vars)

            if not table_created:
                cur.execute(f'CREATE TABLE "{schema_name}"."{step.alias}" (empty_result TEXT)')
                pg_conn.commit()
                return 0

            cur.execute(f'SELECT COUNT(*) FROM "{schema_name}"."{step.alias}"')
            count = cur.fetchone()[0]
        pg_conn.commit()
        return int(count)

    bind_vars = _extract_bind_params(step.sql_text, scalar_params)
    with pg_conn.cursor() as cur:
        cur.execute(f'SET search_path TO "{schema_name}", public')
        cur.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{step.alias}"')
        cur.execute(f'CREATE TABLE "{schema_name}"."{step.alias}" AS {pg_sql}', bind_vars)
        cur.execute(f'SELECT COUNT(*) FROM "{schema_name}"."{step.alias}"')
        count = cur.fetchone()[0]
    pg_conn.commit()
    return int(count)
def _read_pg_table_as_df(pg_conn: psycopg.Connection, schema_name: str, table_name: str) -> pl.DataFrame:
    with pg_conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s AND column_name != '__row_num'
            ORDER BY ordinal_position
            """,
            (schema_name, table_name),
        )
        export_cols = [r[0] for r in cur.fetchall()]
        if not export_cols:
            return pl.DataFrame()

        cols_sql = ", ".join(f'"{c}"' for c in export_cols)
        order_sql = 'ORDER BY "__row_num" ASC' if _has_row_num(cur, schema_name, table_name) else ""

        buf = io.BytesIO()
        copy_query = f'COPY (SELECT {cols_sql} FROM "{schema_name}"."{table_name}" {order_sql}) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)'
        with cur.copy(copy_query) as copy:
            while data := copy.read():
                buf.write(data)

    buf.seek(0)
    if buf.getbuffer().nbytes == 0:
        return pl.DataFrame()
    return pl.read_csv(buf, infer_schema_length=0)


def _split_df_for_xlsx_sheets(base_sheet: str, df: pl.DataFrame) -> list[tuple[str, pl.DataFrame]]:
    """Разбивает DataFrame на листы не более MAX_XLSX_ROWS_PER_SHEET строк (на каждом листе сохраняется шапка)"""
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


def _export_by_rules(
    pg_conn: psycopg.Connection,
    schema_name: str,
    exports: list[PipelineExport],
    params_values: dict[str, Any],
    run_id: int,
) -> tuple[str, int]:
    """Формирует один файл (.xlsx/.csv/.parquet), многолистовой Excel (с авторазбивкой по 999999 строк) или .zip"""
    out_dir = Path(settings.STORAGE_ROOT) / "outputs" / f"run_{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    generated_files: list[Path] = []
    xlsx_sheets_map: dict[Path, list[tuple[str, pl.DataFrame]]] = {}
    total_rows = 0

    for exp in exports:
        df = _read_pg_table_as_df(pg_conn, schema_name, exp.source_alias)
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
            file_path = out_dir / f"{safe_name}.csv"
            df.write_csv(file_path, separator=";")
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


def execute_pipeline_run(run_id: int) -> None:
    with session_maker() as db:
        run = db.get(PipelineRun, run_id)
        if not run or not run.version:
            return

        run.status = "running"
        db.commit()

        schema_name = f"run_{run.id}"
        pg_dsn = settings.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")

        try:
            with psycopg.connect(pg_dsn) as pg_conn:
                with pg_conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                    cur.execute(f'CREATE SCHEMA "{schema_name}"')
                pg_conn.commit()

                for step in run.version.steps:
                    if step.step_type == StepType.SOURCE:
                        _execute_source_step(pg_conn, schema_name, step, run.params_values)
                    elif step.step_type == StepType.SQL:
                        _execute_sql_step(pg_conn, schema_name, step, run.params_values)
                    else:
                        raise ValueError(f"Тип шага '{step.step_type}' пока не реализован")

                if not run.version.exports:
                    raise ValueError("В версии пайплайна не настроены правила выгрузки (exports)")

                rel_file, total_rows = _export_by_rules(
                    pg_conn, schema_name, run.version.exports, run.params_values, run.id
                )

                with pg_conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                pg_conn.commit()

            run.status = "done"
            run.result_file_path = rel_file
            run.row_count = total_rows
            run.finished_at = datetime.now(timezone.utc)
            db.commit()

        except Exception as exc:
            db.rollback()
            try:
                with psycopg.connect(pg_dsn) as clean_conn:
                    with clean_conn.cursor() as cur:
                        cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                    clean_conn.commit()
            except Exception:
                pass

            run = db.get(PipelineRun, run_id)
            if run:
                run.status = "failed"
                run.error_message = str(exc)
                run.finished_at = datetime.now(timezone.utc)
                db.commit()