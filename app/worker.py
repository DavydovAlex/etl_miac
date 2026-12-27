import logging
import os
import signal
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

# Импортируем все модели, чтобы SQLAlchemy корректно собрала метаданные при старте воркера
import app.modules.auth.models  # noqa: F401
import app.modules.datasets.models  # noqa: F401
import app.modules.folders.models  # noqa: F401
import app.modules.pipelines.models  # noqa: F401

from app.core.database import Base, engine, session_maker
from app.modules.datasets.models import DbConnection
from app.modules.pipelines.enums import RunStatus, StepType
from app.modules.pipelines.models import PipelineRun
from app.modules.pipelines.services.runner import execute_pipeline_run

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [WORKER] %(levelname)s: %(message)s",
)
logger = logging.getLogger("etl_worker")

_stop_requested = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _stop_requested
    logger.info("Получен сигнал остановки (%s), завершаем текущие задачи...", signum)
    _stop_requested = True


def _recover_stale_runs() -> None:
    """Возвращает в очередь задачи, которые зависли в 'running' при прошлом падении воркера."""
    with session_maker() as db:
        stale = list(db.scalars(select(PipelineRun).where(PipelineRun.status == RunStatus.RUNNING)).all())
        if stale:
            for r in stale:
                r.status = RunStatus.PENDING
            db.commit()
            logger.info("Восстановлено зависших запусков в очередь: %d", len(stale))


def _get_run_connection_ids(run: PipelineRun) -> set[int]:
    """Возвращает ID всех внешних БД, которые используются в шагах этого запуска."""
    if not run.version:
        return set()
    conn_ids: set[int] = set()
    for step in run.version.steps:
        if step.step_type == StepType.DATASET and step.dataset:
            ds_ver = step.dataset_version or step.dataset.active_version
            if ds_ver and ds_ver.connection_id:
                conn_ids.add(ds_ver.connection_id)
    return conn_ids


def _can_acquire_db_quotas(db: Session, candidate: PipelineRun) -> bool:
    """Проверяет, не превышен ли max_concurrent_sessions по БД для данного запуска."""
    needed_conn_ids = _get_run_connection_ids(candidate)
    if not needed_conn_ids:
        return True

    active_runs = list(db.scalars(select(PipelineRun).where(PipelineRun.status == RunStatus.RUNNING)).all())
    usage_counts: dict[int, int] = {cid: 0 for cid in needed_conn_ids}
    for ar in active_runs:
        for cid in _get_run_connection_ids(ar):
            if cid in usage_counts:
                usage_counts[cid] += 1

    conns = list(db.scalars(select(DbConnection).where(DbConnection.id.in_(needed_conn_ids))).all())
    for conn in conns:
        if usage_counts.get(conn.id, 0) >= conn.max_concurrent_sessions:
            return False

    return True


def _claim_next_run() -> int | None:
    """Атомарно забирает следующую подходящую задачу из очереди через SKIP LOCKED."""
    with session_maker() as db:
        pending_runs = list(
            db.scalars(
                select(PipelineRun)
                .where(PipelineRun.status == RunStatus.PENDING)
                .order_by(PipelineRun.id.asc())
                .limit(25)
                .with_for_update(skip_locked=True, of=PipelineRun)
            ).all()
        )

        for candidate in pending_runs:
            if _can_acquire_db_quotas(db, candidate):
                candidate.status = RunStatus.RUNNING
                db.commit()
                return candidate.id

        db.rollback()
        return None


def _process_single_run(run_id: int) -> None:
    logger.info("Старт выполнения запуска #%d", run_id)
    try:
        execute_pipeline_run(run_id)
        logger.info("Запуск #%d завершен", run_id)
    except Exception:
        logger.exception("Непредвиденная ошибка при выполнении запуска #%d", run_id)


def main() -> None:
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    Base.metadata.create_all(bind=engine)

    max_workers = int(os.getenv("WORKER_THREADS", "4"))
    poll_interval = float(os.getenv("WORKER_POLL_SEC", "1.5"))

    _recover_stale_runs()
    logger.info("Фоновый воркер запущен (потоков: %d, интервал опроса: %.1fс)", max_workers, poll_interval)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        active_futures = set()
        while not _stop_requested:
            active_futures = {f for f in active_futures if not f.done()}

            while len(active_futures) < max_workers and not _stop_requested:
                run_id = _claim_next_run()
                if run_id is None:
                    break
                future = pool.submit(_process_single_run, run_id)
                active_futures.add(future)

            time.sleep(poll_interval)


if __name__ == "__main__":
    main()