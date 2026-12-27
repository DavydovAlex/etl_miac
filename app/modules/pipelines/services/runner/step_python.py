from typing import Any

import polars as pl

from app.modules.pipelines.handlers.registry import HandlerContext, get_handler
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.context import RunContext


def execute_python_handler(
    ctx: RunContext,
    target_alias: str,
    handler_name: str,
    scalar_params: dict[str, Any],
) -> int:
    # Импорт пакета гарантирует регистрацию всех @register_handler
    import app.modules.pipelines.handlers  # noqa: F401

    func = get_handler(handler_name)
    h_ctx = HandlerContext(
        pg_conn=ctx.pg_conn,
        schema_name=ctx.schema_name,
        target_alias=target_alias,
        params=scalar_params,
    )
    result = func(h_ctx)

    if isinstance(result, pl.DataFrame):
        return h_ctx.write_table(result)
    if isinstance(result, int):
        return result
    return 0


def execute_python_step(ctx: RunContext, step: PipelineStep) -> int:
    if not step.handler_name:
        raise ValueError(f"В шаге '{step.alias}' не указано имя Python-обработчика")

    scalar_params = ctx.resolve_params(step)
    return execute_python_handler(ctx, step.alias, step.handler_name, scalar_params)