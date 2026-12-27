from typing import Any

import polars as pl
import psycopg

from app.modules.pipelines.handlers.registry import HandlerContext, get_handler
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.params import resolve_step_scalar_params

def execute_python_handler(
    pg_conn: psycopg.Connection,
    schema_name: str,
    target_alias: str,
    handler_name: str,
    scalar_params: dict[str, Any],
) -> int:
    # Импорт пакета гарантирует регистрацию всех @register_handler
    import app.modules.pipelines.handlers  # noqa: F401

    func = get_handler(handler_name)
    ctx = HandlerContext(
        pg_conn=pg_conn,
        schema_name=schema_name,
        target_alias=target_alias,
        params=scalar_params,
    )
    result = func(ctx)

    if isinstance(result, pl.DataFrame):
        return ctx.write_table(result)
    if isinstance(result, int):
        return result
    return 0

def execute_python_step(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    params_values: dict[str, Any],
) -> int:
    if not step.handler_name:
        raise ValueError(f"В шаге '{step.alias}' не указано имя Python-обработчика")

    scalar_params = resolve_step_scalar_params(step, None, params_values)
    return execute_python_handler(
        pg_conn, schema_name, step.alias, step.handler_name, scalar_params
    )