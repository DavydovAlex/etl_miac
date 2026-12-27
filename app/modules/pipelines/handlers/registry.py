from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import polars as pl
import psycopg

from app.modules.pipelines.services.runner.pg_storage import (
    read_pg_table_as_df,
    stream_rows_to_pg_copy,
)

@dataclass
class HandlerContext:
    pg_conn: psycopg.Connection
    schema_name: str
    target_alias: str
    params: dict[str, Any]

    def read_table(self, table_alias: str) -> pl.DataFrame:
        """Читает любую таблицу из текущей временной схемы run_{id} как Polars DataFrame."""
        return read_pg_table_as_df(self.pg_conn, self.schema_name, table_alias.strip().lower())

    def write_table(self, df: pl.DataFrame, table_alias: str | None = None) -> int:
        """Записывает Polars DataFrame в целевую таблицу текущего шага через COPY."""
        dest = (table_alias or self.target_alias).strip().lower()
        return stream_rows_to_pg_copy(
            self.pg_conn, self.schema_name, dest, df.columns, [df.rows()]
        )

HandlerFunc = Callable[[HandlerContext], pl.DataFrame | int | None]

_HANDLERS: dict[str, HandlerFunc] = {}

def register_handler(name: str) -> Callable[[HandlerFunc], HandlerFunc]:
    """Декоратор для регистрации Python-сборщика или трансформера."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Имя обработчика не может быть пустым")

    def decorator(func: HandlerFunc) -> HandlerFunc:
        _HANDLERS[clean_name] = func
        return func

    return decorator

def get_handler(name: str) -> HandlerFunc:
    handler = _HANDLERS.get(name.strip())
    if not handler:
        available = ", ".join(sorted(_HANDLERS.keys())) or "нет зарегистрированных"
        raise ValueError(
            f"Python-обработчик '{name}' не найден. Доступные: {available}"
        )
    return handler

def list_registered_handlers() -> list[str]:
    return sorted(_HANDLERS.keys())