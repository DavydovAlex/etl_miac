from datetime import datetime, timezone

import psycopg

from app.core.config import settings
from app.core.database import session_maker
from app.modules.pipelines.enums import RunStatus, StepType
from app.modules.pipelines.models import PipelineRun
from app.modules.pipelines.services.runner.exporter import export_by_rules
from app.modules.pipelines.services.runner.step_dataset import execute_dataset_step
from app.modules.pipelines.services.runner.step_sql import execute_sql_step
from app.modules.pipelines.services.runner.step_datamart import execute_datamart_write_step
from app.modules.pipelines.services.runner.step_python import execute_python_step
def execute_pipeline_run(run_id: int) -> None:
    with session_maker() as db:
        run = db.get(PipelineRun, run_id)
        if not run or not run.version:
            return

        run.status = RunStatus.RUNNING
        db.commit()

        schema_name = f"run_{run.id}"
        pg_dsn = settings.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")

        try:
            with psycopg.connect(pg_dsn) as pg_conn:
                with pg_conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                    cur.execute(f'CREATE SCHEMA "{schema_name}"')
                pg_conn.commit()
                datamart_rows_written = 0
                for step in run.version.steps:
                    if step.step_type == StepType.DATASET:
                        execute_dataset_step(pg_conn, schema_name, step, run.params_values)
                    elif step.step_type == StepType.SQL:
                        execute_sql_step(pg_conn, schema_name, step, run.params_values)
                    elif step.step_type == StepType.DATAMART_WRITE:
                        datamart_rows_written += execute_datamart_write_step(
                            pg_conn, schema_name, step, run.params_values
                        )
                    elif step.step_type == StepType.PYTHON:
                        execute_python_step(pg_conn, schema_name, step, run.params_values)
                    else:
                        raise ValueError(f"Тип шага '{step.step_type}' пока не реализован")

                if run.version.exports:
                    rel_file, total_rows = export_by_rules(
                        pg_conn, schema_name, run.version.exports, run.params_values, run.id
                    )
                elif datamart_rows_written > 0:
                    rel_file, total_rows = None, datamart_rows_written
                else:
                    raise ValueError("В версии пайплайна не настроены правила выгрузки или записи в витрину")

                rel_file, total_rows = export_by_rules(
                    pg_conn, schema_name, run.version.exports, run.params_values, run.id
                )

                with pg_conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                pg_conn.commit()

            run.status = RunStatus.DONE
            run.result_file_path = rel_file
            run.row_count = total_rows
            run.finished_at = datetime.now(timezone.utc)
            db.commit()

        except Exception as exc:
            try:
                with psycopg.connect(pg_dsn) as pg_conn:
                    with pg_conn.cursor() as cur:
                        cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                    pg_conn.commit()
            except Exception:
                pass

            run.status = RunStatus.FAILED
            run.error_message = str(exc)
            run.finished_at = datetime.now(timezone.utc)
            db.commit()


__all__ = ["execute_pipeline_run"]