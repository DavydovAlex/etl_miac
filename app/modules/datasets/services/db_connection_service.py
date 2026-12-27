import time
import psycopg
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret
from app.modules.datasets.connectors.oracle import open_oracle_connection
from app.modules.datasets.enums import DbType
from app.modules.datasets.models import DbConnection

class DbConnectionServiceError(ValueError):
    pass

def list_connections(db: Session) -> list[DbConnection]:
    return list(db.scalars(select(DbConnection).order_by(DbConnection.name)).all())

def create_connection(
    db: Session,
    name: str,
    db_type: str,
    host: str,
    port: int,
    service_name: str,
    connect_identifier_type: str,
    server_mode: str,
    username: str,
    password: str,
    max_concurrent_sessions: int,
    query_timeout_sec: int,
) -> DbConnection:
    clean_name = name.strip()
    if db.scalar(select(DbConnection).where(DbConnection.name == clean_name)):
        raise DbConnectionServiceError("Подключение с таким именем уже существует")

    conn = DbConnection(
        name=clean_name,
        db_type=db_type,
        host=host.strip(),
        port=port,
        service_name=service_name.strip(),
        connect_identifier_type=connect_identifier_type,
        server_mode=server_mode,
        username=username.strip(),
        encrypted_password=encrypt_secret(password),
        max_concurrent_sessions=max_concurrent_sessions,
        query_timeout_sec=query_timeout_sec,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn

def update_connection(
    db: Session,
    conn_id: int,
    name: str,
    host: str,
    port: int,
    service_name: str,
    connect_identifier_type: str,
    server_mode: str,
    username: str,
    new_password: str,
    max_concurrent_sessions: int,
    query_timeout_sec: int,
) -> DbConnection:
    conn = db.get(DbConnection, conn_id)
    if not conn:
        raise LookupError("Подключение не найдено")

    conn.name = name.strip()
    conn.host = host.strip()
    conn.port = port
    conn.service_name = service_name.strip()
    conn.connect_identifier_type = connect_identifier_type
    conn.server_mode = server_mode
    conn.username = username.strip()
    conn.max_concurrent_sessions = max_concurrent_sessions
    conn.query_timeout_sec = query_timeout_sec

    if new_password.strip():
        conn.encrypted_password = encrypt_secret(new_password.strip())

    db.commit()
    return conn

def test_connection(db: Session, conn_id: int) -> int:
    """Проверяет подключение и возвращает время отклика в миллисекундах."""
    conn = db.get(DbConnection, conn_id)
    if not conn:
        raise LookupError("Не найдено")

    t0 = time.perf_counter()
    if conn.db_type == DbType.ORACLE:
        with open_oracle_connection(conn) as c:
            with c.cursor() as cur:
                cur.execute("SELECT 1 FROM DUAL")
                cur.fetchone()
    elif conn.db_type == DbType.POSTGRES:
        password = decrypt_secret(conn.encrypted_password)
        dsn = f"postgresql://{conn.username}:{password}@{conn.host}:{conn.port}/{conn.service_name}"
        with psycopg.connect(dsn, connect_timeout=5) as c:
            with c.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()

    return int((time.perf_counter() - t0) * 1000)

def delete_connection(db: Session, conn_id: int) -> None:
    conn = db.get(DbConnection, conn_id)
    if not conn:
        raise LookupError("Подключение не найдено")

    db.delete(conn)
    db.commit()