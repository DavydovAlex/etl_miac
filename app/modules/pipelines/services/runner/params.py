import re
from datetime import date
from typing import Any

import psycopg

from app.modules.datasets.models import DatasetVersion
from app.modules.pipelines.enums import BindingSourceMode
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.pg_storage import has_row_num


def format_step_param(val: Any, param_type: str) -> Any:
    """Конвертирует дату из YYYY-MM-DD в DD.MM.YYYY для совместимости с to_date(:param, 'dd.mm.yyyy')."""
    if val is None or val == "":
        return val
    if param_type == "date" and isinstance(val, str):
        clean = val.strip()[:10]
        try:
            return date.fromisoformat(clean).strftime("%d.%m.%Y")
        except ValueError:
            return val
    return val


def resolve_step_scalar_params(
    step: PipelineStep,
    dataset_version: DatasetVersion | None,
    params_values: dict[str, Any],
) -> dict[str, Any]:
    """Собирает скалярные bind-переменные для шага с учетом их типов."""
    type_map: dict[str, str] = {}
    if dataset_version and dataset_version.params:
        for p in dataset_version.params:
            type_map[p.param_name] = p.param_type
    for inp in step.inputs:
        type_map[inp.param_name] = inp.param_type

    resolved: dict[str, Any] = {
        k: format_step_param(v, type_map.get(k, "text"))
        for k, v in params_values.items()
        if not k.startswith("__") and "__" not in k
    }

    prefix = f"step_{step.step_order}__"
    for k, v in params_values.items():
        if k.startswith(prefix):
            pname = k[len(prefix):]
            resolved[pname] = format_step_param(v, type_map.get(pname, "text"))

    for inp in step.inputs:
        if inp.source_mode == BindingSourceMode.MANUAL:
            step_key = f"step_{step.step_order}__{inp.param_name}"
            raw_val = params_values.get(step_key, params_values.get(inp.param_name))
            if raw_val is not None:
                resolved[inp.param_name] = format_step_param(raw_val, inp.param_type)

        elif inp.source_mode == BindingSourceMode.FROM_STEP_PARAM and inp.ref_step_order and inp.ref_param_name:
            ref_key = f"step_{inp.ref_step_order}__{inp.ref_param_name}"
            raw_val = params_values.get(ref_key, params_values.get(inp.ref_param_name))
            if raw_val is not None:
                resolved[inp.param_name] = format_step_param(raw_val, inp.param_type)

    return resolved


def extract_bind_params(sql_text: str, scalar_params: dict[str, Any]) -> dict[str, Any]:
    used_names = set(re.findall(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", sql_text))
    return {k: v for k, v in scalar_params.items() if k in used_names}


def fetch_driver_rows(
    pg_conn: psycopg.Connection,
    schema_name: str,
    step: PipelineStep,
    row_inputs: list[Any],
) -> tuple[str, list[dict[str, Any]]]:
    """Читает строки из таблицы предыдущего шага с сохранением порядка (__row_num)."""
    driver_cfg = (step.config or {}).get("row_driver") or {}
    source_alias = driver_cfg.get("source_alias") or row_inputs[0].ref_table_alias
    deduplicate = bool(driver_cfg.get("deduplicate", False))

    if not source_alias:
        raise ValueError(f"В шаге '{step.alias}' не указана таблица предыдущего шага для построчной обработки")

    col_mappings = [
        (inp.param_name, inp.ref_column_name.strip().lower())
        for inp in row_inputs
        if inp.ref_column_name
    ]
    if not col_mappings:
        raise ValueError(f"В шаге '{step.alias}' не указаны колонки для построчной привязки")

    unique_src_cols = list(dict.fromkeys(src_col for _, src_col in col_mappings))
    cols_sql = ", ".join(f'"{c}"' for c in unique_src_cols)

    with pg_conn.cursor() as cur:
        has_num = has_row_num(cur, schema_name, source_alias)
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
    bind_dicts = [
        {param_name: r[col_idx_map[src_col]] for param_name, src_col in col_mappings}
        for r in raw_rows
    ]
    return source_alias, bind_dicts


def expand_in_clause_batch(
    sql_text: str,
    param_name: str,
    values: list[Any],
    is_oracle: bool = True,
    fixed_size: int = 999,
) -> tuple[str, dict[str, Any]]:
    """
    Заменяет `col IN (:param_name)` на фиксированное число bind-переменных (999 для Oracle).
    Неполный хвост дополняется None, благодаря чему текст SQL на каждом батче
    остается идентичным и парсится в БД ровно один раз.
    """
    if not values:
        return sql_text, {}

    pattern = re.compile(
        rf"([a-zA-Z0-9_.\"]+)\s+IN\s*\(\s*:{re.escape(param_name)}\s*\)",
        flags=re.IGNORECASE,
    )

    if not is_oracle:
        placeholders = [f"%({param_name}_{i})s" for i in range(len(values))]
        bind_dict = {f"{param_name}_{i}": val for i, val in enumerate(values)}
        new_sql, count = pattern.subn(rf"\1 IN ({', '.join(placeholders)})", sql_text)
        if count == 0:
            raise ValueError(f"В SQL не найдена конструкция 'колонка IN (:{param_name})'")
        return new_sql, bind_dict

    padded = list(values[:fixed_size])
    if len(padded) < fixed_size:
        padded.extend([None] * (fixed_size - len(padded)))

    placeholders = [f":{param_name}_{i}" for i in range(fixed_size)]
    bind_dict = {f"{param_name}_{i}": val for i, val in enumerate(padded)}

    new_sql, count = pattern.subn(rf"\1 IN ({', '.join(placeholders)})", sql_text)
    if count == 0:
        raise ValueError(f"В SQL не найдена конструкция 'колонка IN (:{param_name})'")

    return new_sql, bind_dict

def to_pg_named_sql(sql_text: str) -> str:
    """Конвертирует bind-переменные формата :param в формат psycopg %(param)s."""
    return re.sub(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", sql_text)