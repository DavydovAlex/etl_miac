from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl
import psycopg

from app.modules.datasets.models import DatasetColumn, DatasetVersion
from app.modules.pipelines.models import PipelineStep
from app.modules.pipelines.services.runner.params import resolve_step_scalar_params
from app.modules.pipelines.services.runner.pg_storage import (
    read_pg_table_as_df,
    stream_rows_to_pg_copy,
)

@dataclass
class RunContext:
    """Единый контекст выполнения одного запуска пайплайна (схема run_{id} + параметры)."""

    run_id: int
    pg_conn: psycopg.Connection
    schema_name: str
    params_values: dict[str, Any]

    def resolve_params(
        self, step: PipelineStep, ds_version: DatasetVersion | None = None
    ) -> dict[str, Any]:
        return resolve_step_scalar_params(step, ds_version, self.params_values)

    def copy_rows(
        self,
        table_alias: str,
        raw_columns: list[str],
        row_batches: Iterable[Sequence[Sequence[Any]]],
        schema_cols: list[DatasetColumn] | None = None,
    ) -> int:
        return stream_rows_to_pg_copy(
            self.pg_conn, self.schema_name, table_alias, raw_columns, row_batches, schema_cols
        )

    def read_df(self, table_alias: str) -> pl.DataFrame:
        return read_pg_table_as_df(self.pg_conn, self.schema_name, table_alias)

    def commit(self) -> None:
        self.pg_conn.commit()