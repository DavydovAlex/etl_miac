import psycopg

from app.core.utils import sanitize_ident
from app.modules.pipelines.enums import DatamartWriteMode
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.context import RunContext


def _require_ident(name: str) -> str:
    clean = sanitize_ident(name)
    if not clean:
        raise ValueError(f"Некорректный SQL-идентификатор: '{name}'")
    return clean


def _get_table_columns_with_types(
    cur: psycopg.Cursor, schema_name: str, table_name: str
) -> list[tuple[str, str]]:
    cur.execute(
        """
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s AND column_name != '__row_num'
        ORDER BY ordinal_position
        """,
        (schema_name, table_name),
    )
    return [(r[0], r[1]) for r in cur.fetchall()]


def execute_datamart_write_step(ctx: RunContext, step: PipelineStep) -> int:
    cfg = step.config or {}
    source_alias = _require_ident(cfg.get("source_alias") or "")
    target_table = _require_ident(cfg.get("target_table") or step.alias)
    write_mode = cfg.get("write_mode") or DatamartWriteMode.REPLACE_SLICE
    slice_col = str(cfg.get("slice_column") or "").strip().lower()
    slice_param = str(cfg.get("slice_param") or slice_col).strip()
    raw_indexes = str(cfg.get("index_columns") or "")

    scalar_params = ctx.resolve_params(step)

    with ctx.pg_conn.cursor() as cur:
        cur.execute('CREATE SCHEMA IF NOT EXISTS "datamarts"')

        src_cols = _get_table_columns_with_types(cur, ctx.schema_name, source_alias)
        if not src_cols:
            raise ValueError(f"Исходная таблица '{source_alias}' пуста или не найдена")

        # 1. Если целевой витрины еще нет — создаем ее по структуре исходной таблицы
        existing_cols = _get_table_columns_with_types(cur, "datamarts", target_table)
        if not existing_cols:
            col_defs = ['"id" BIGSERIAL PRIMARY KEY', '"_loaded_at" TIMESTAMPTZ DEFAULT NOW()']
            for col_name, pg_type in src_cols:
                col_defs.append(f'"{col_name}" {pg_type}')
            cur.execute(f'CREATE TABLE "datamarts"."{target_table}" ({", ".join(col_defs)})')
            target_col_names = {c[0] for c in src_cols}
        else:
            target_col_names = {c[0] for c in existing_cols}

        common_cols = [c[0] for c in src_cols if c[0] in target_col_names]
        if not common_cols:
            raise ValueError(
                f"Нет общих колонок между '{source_alias}' и витриной 'datamarts.{target_table}'"
            )

        # 2. Очистка перед вставкой в зависимости от режима
        if write_mode == DatamartWriteMode.REPLACE_ALL:
            cur.execute(f'TRUNCATE TABLE "datamarts"."{target_table}"')

        elif write_mode == DatamartWriteMode.REPLACE_SLICE:
            if not slice_col:
                raise ValueError("Для режима перезаписи среза не указана колонка фильтрации")
            clean_slice_col = _require_ident(slice_col)
            if clean_slice_col not in target_col_names:
                raise ValueError(f"Колонка '{clean_slice_col}' отсутствует в витрине 'datamarts.{target_table}'")

            slice_val = scalar_params.get(slice_param)
            if slice_val is None or str(slice_val).strip() == "":
                raise ValueError(f"Не передано значение параметра ':{slice_param}' для перезаписи среза")

            cur.execute(
                f'DELETE FROM "datamarts"."{target_table}" WHERE "{clean_slice_col}"::text = %s',
                (str(slice_val).strip(),),
            )

        # 3. Быстрая вставка данных напрямую внутри PostgreSQL
        cols_sql = ", ".join(f'"{c}"' for c in common_cols)
        cur.execute(
            f'INSERT INTO "datamarts"."{target_table}" ({cols_sql}) '
            f'SELECT {cols_sql} FROM "{ctx.schema_name}"."{source_alias}"'
        )
        inserted_count = cur.rowcount or 0

        # 4. Создание индексов для быстрого поиска по 3+ млн записей
        for raw_idx_col in raw_indexes.split(","):
            if not raw_idx_col.strip():
                continue
            idx_col = _require_ident(raw_idx_col)
            if idx_col in target_col_names:
                idx_name = f"ix_dm_{target_table}_{idx_col}"[:63]
                cur.execute(
                    f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "datamarts"."{target_table}" ("{idx_col}")'
                )

    ctx.commit()
    return int(inserted_count)