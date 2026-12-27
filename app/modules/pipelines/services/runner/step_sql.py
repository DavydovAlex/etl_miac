import re
from typing import Any

from app.modules.pipelines.enums import BindingSourceMode
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.context import RunContext
from app.modules.pipelines.services.runner.params import (
    extract_bind_params,
    fetch_driver_rows,
)


def _to_pg_named(sql_text: str) -> str:
    return re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", sql_text)


def execute_sql_step(ctx: RunContext, step: PipelineStep) -> int:
    if not step.sql_text:
        raise ValueError(f"Пустой SQL-запрос в шаге '{step.alias}'")

    scalar_params = ctx.resolve_params(step)
    row_inputs = [i for i in step.inputs if i.source_mode == BindingSourceMode.FROM_STEP_ROWS]
    compiled_sql = _to_pg_named(step.sql_text)

    with ctx.pg_conn.cursor() as cur:
        cur.execute(f'SET LOCAL search_path TO "{ctx.schema_name}", public')

        if not row_inputs:
            bind_vars = extract_bind_params(step.sql_text, scalar_params)
            cur.execute(
                f'CREATE TABLE "{ctx.schema_name}"."{step.alias}" AS {compiled_sql}',
                bind_vars,
            )
        else:
            _, driver_rows = fetch_driver_rows(ctx.pg_conn, ctx.schema_name, step, row_inputs)
            if not driver_rows:
                cur.execute(
                    f'CREATE TABLE "{ctx.schema_name}"."{step.alias}" AS {compiled_sql} LIMIT 0',
                    extract_bind_params(step.sql_text, scalar_params),
                )
            else:
                for idx, row_vars in enumerate(driver_rows):
                    merged = {**scalar_params, **row_vars}
                    bind_vars = extract_bind_params(step.sql_text, merged)
                    if idx == 0:
                        cur.execute(
                            f'CREATE TABLE "{ctx.schema_name}"."{step.alias}" AS {compiled_sql}',
                            bind_vars,
                        )
                    else:
                        cur.execute(
                            f'INSERT INTO "{ctx.schema_name}"."{step.alias}" {compiled_sql}',
                            bind_vars,
                        )

        cur.execute(
            f'ALTER TABLE "{ctx.schema_name}"."{step.alias}" ADD COLUMN "__row_num" BIGSERIAL'
        )
        cur.execute(f'SELECT COUNT(*) FROM "{ctx.schema_name}"."{step.alias}"')
        row_count = int(cur.fetchone()[0])

    ctx.commit()
    return row_count