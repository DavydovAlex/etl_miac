import time
import psycopg
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.connectors.oracle import open_oracle_connection
from app.database import DbSession
from app.dependencies import AdminUser
from app.enums import DB_TYPE_LABELS, DbType
from app.models.sources import DbConnection
from app.security import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/admin/connections", tags=["admin-connections"])
templates = Jinja2Templates(directory="app/templates")


@router.get("", response_class=HTMLResponse)
def connections_page(
    request: Request,
    db: DbSession,
    current_user: AdminUser,
):
    connections = list(db.scalars(select(DbConnection).order_by(DbConnection.name)).all())
    return templates.TemplateResponse(
        request,
        "admin/connections.html",
        {
            "user": current_user,
            "connections": connections,
            "db_types": DB_TYPE_LABELS,
        },
    )


@router.post("/create")
def create_connection(
    db: DbSession,
    current_user: AdminUser,
    name: str = Form(...),
    db_type: str = Form(...),
    host: str = Form(...),
    port: int = Form(default=1521),
    service_name: str = Form(...),
    connect_identifier_type: str = Form(default="service_name"),
    server_mode: str = Form(default="dedicated"),
    username: str = Form(...),
    password: str = Form(...),
    max_concurrent_sessions: int = Form(default=2),
    query_timeout_sec: int = Form(default=5400),
):
    clean_name = name.strip()
    if db.scalar(select(DbConnection).where(DbConnection.name == clean_name)):
        raise HTTPException(status_code=400, detail="Подключение с таким именем уже существует")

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
    return RedirectResponse(url="/admin/connections", status_code=303)


@router.post("/{conn_id}/update")
def update_connection(
    conn_id: int,
    db: DbSession,
    current_user: AdminUser,
    name: str = Form(...),
    host: str = Form(...),
    port: int = Form(...),
    service_name: str = Form(...),
    connect_identifier_type: str = Form(default="service_name"),
    server_mode: str = Form(default="dedicated"),
    username: str = Form(...),
    new_password: str = Form(default=""),
    max_concurrent_sessions: int = Form(default=2),
    query_timeout_sec: int = Form(default=5400),
):
    conn = db.get(DbConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Подключение не найдено")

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
    return RedirectResponse(url="/admin/connections", status_code=303)


@router.post("/{conn_id}/test", response_class=HTMLResponse)
def test_connection(
    conn_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    conn = db.get(DbConnection, conn_id)
    if not conn:
        return HTMLResponse('<span class="badge bg-danger-lt">Не найдено</span>')

    t0 = time.perf_counter()
    try:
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

        ms = int((time.perf_counter() - t0) * 1000)
        return HTMLResponse(f'<span class="badge bg-success-lt">OK ({ms} мс)</span>')
    except Exception as exc:
        err_msg = str(exc)[:140]
        return HTMLResponse(f'<span class="badge bg-danger-lt" title="{err_msg}">Ошибка: {err_msg}</span>')


@router.post("/{conn_id}/delete")
def delete_connection(
    conn_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    conn = db.get(DbConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Подключение не найдено")

    db.delete(conn)
    db.commit()
    return RedirectResponse(url="/admin/connections", status_code=303)