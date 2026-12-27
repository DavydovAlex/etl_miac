import io
import re
from typing import Any

import polars as pl
import psycopg

from app.modules.datasets.enums import ColumnDataType
from app.modules.datasets.models import DatasetColumn

PG_TYPE_MAP: dict[str, str] = {
    ColumnDataType.STRING: "TEXT",
    ColumnDataType.INT: "BIGINT",
    ColumnDataType.FLOAT: "NUMERIC",
    ColumnDataType.DATE: "DATE",
    ColumnDataType.DATETIME: "TIMESTAMP",
    ColumnDataType.BOOL: "BOOLEAN",
}


def sanitize_col(name: str, idx: int) -> str:
    clean = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_]", "_", str(name).strip().lower()).strip("_")
    return clean or f"col_{idx}"


def has_row_num(cur: psycopg.Cursor, schema_name: str, table_name: str) -> bool:
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s AND column_name = '__row_num'
        """,
        (schema_name, table_name),
    )
    return cur.fetchone() is not None


def stream_rows_to_pg_copy(
    pg_conn: psycopg.Connection,
    schema_name: str,
    table_name: str,
    columns: list[str],
    rows_iter: Any,
    schema_columns: list[DatasetColumn] | None = None,
) -> int:
    """Создает таблицу в схеме run_{id} со счетчиком __row_num и заливает поток через COPY."""
    field_types = {c.field_name.lower(): c.data_type for c in (schema_columns or [])}

    safe_cols: list[str] = []
    col_defs: list[str] = []
    seen: set[str] = set()

    for i, c in enumerate(columns, start=1):
        col = sanitize_col(c, i)
        if col == "__row_num":
            continue
        if col in seen:
            col = f"{col}_{i}"
        seen.add(col)
        safe_cols.append(col)

        dtype_key = field_types.get(col, ColumnDataType.STRING)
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
                        if val is None or (
                            str(val).strip() == ""
                            and field_types.get(col_name, ColumnDataType.STRING) != ColumnDataType.STRING
                        ):
                            formatted_row.append(None)
                        else:
                            formatted_row.append(str(val))
                    copy.write_row(formatted_row)
                    total += 1
    pg_conn.commit()
    return total


def read_pg_table_as_df(pg_conn: psycopg.Connection, schema_name: str, table_name: str) -> pl.DataFrame:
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
        order_sql = 'ORDER BY "__row_num" ASC' if has_row_num(cur, schema_name, table_name) else ""

        buf = io.BytesIO()
        copy_query = (
            f'COPY (SELECT {cols_sql} FROM "{schema_name}"."{table_name}" {order_sql}) '
            f"TO STDOUT WITH (FORMAT CSV, HEADER TRUE)"
        )
        with cur.copy(copy_query) as copy:
            while data := copy.read():
                buf.write(data)

    buf.seek(0)
    if buf.getbuffer().nbytes == 0:
        return pl.DataFrame()
    return pl.read_csv(buf, infer_schema_length=0)