from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from app.core.security import decrypt_secret
from app.modules.datasets.models import DbConnection

@contextmanager
def open_postgres_connection(conn_cfg: DbConnection) -> Iterator[psycopg.Connection]:
    password = decrypt_secret(conn_cfg.encrypted_password)
    conninfo = (
        f"host={conn_cfg.host} "
        f"port={conn_cfg.port} "
        f"dbname={conn_cfg.service_name} "
        f"user={conn_cfg.username} "
        f"password={password}"
    )
    options = (
        f"-c statement_timeout={conn_cfg.query_timeout_sec * 1000}"
        if conn_cfg.query_timeout_sec
        else ""
    )
    with psycopg.connect(conninfo, options=options, connect_timeout=10) as connection:
        yield connection