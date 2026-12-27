import re
from typing import Any

import psycopg

from app.modules.pipelines.enums import BindingSourceMode
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.params import (
    extract_bind_params,
    fetch_driver_rows,
    resolve_step_scalar_params,
)


def execute_sql_step(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    params_values: dict[str, Any],
) -> int:
    if not step.sql_text:
        raise ValueError(f"Пустой SQL-запрос в шаге '{step.alias}'")

    scalar_params = resolve_step_scalar_params(step, None, params_values)
    row_inputs = [inp for inp in step.inputs if inp.source_mode == BindingSourceMode.FROM_STEP_ROWS]
    pg_sql = re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", step.sql_text)

    if row_inputs:
        _, driver_rows = fetch_driver_rows(pg_conn, schema_name, step, row_inputs)
        with pg_conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema_name}", public')
            cur.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{step.alias}"')
            table_created = False
            for row_vars in driver_rows:
                merged_vars = {**scalar_params, **row_vars}
                bind_vars = extract_bind_params(step.sql_text, merged_vars)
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

    bind_vars = extract_bind_params(step.sql_text, scalar_params)
    with pg_conn.cursor() as cur:
        cur.execute(f'SET search_path TO "{schema_name}", public')
        cur.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{step.alias}"')
        cur.execute(f'CREATE TABLE "{schema_name}"."{step.alias}" AS {pg_sql}', bind_vars)
        cur.execute(f'SELECT COUNT(*) FROM "{schema_name}"."{step.alias}"')
        count = cur.fetchone()[0]
    pg_conn.commit()
    return int(count)