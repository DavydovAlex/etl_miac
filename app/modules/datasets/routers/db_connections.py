from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.datasets.enums import DB_TYPE_LABELS
from app.modules.datasets.services import db_connection_service

router = APIRouter(
    prefix="/admin/connections",
    tags=["admin-connections"],
    dependencies=[Depends(require_perm(SystemPermission.DB_MANAGE))],
)

@router.get("", response_class=HTMLResponse)
def connections_page(request: Request, db: DbSession, current_user: CurrentUser):
    return templates.TemplateResponse(
        request,
        "datasets/connections.html",
        {
            "user": current_user,
            "connections": db_connection_service.list_connections(db),
            "db_types": DB_TYPE_LABELS,
        },
    )

@router.post("/create")
def create_connection(
    db: DbSession,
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
    try:
        db_connection_service.create_connection(
            db, name, db_type, host, port, service_name,
            connect_identifier_type, server_mode, username, password,
            max_concurrent_sessions, query_timeout_sec,
        )
    except db_connection_service.DbConnectionServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url="/admin/connections", status_code=303)

@router.post("/{conn_id}/update")
def update_connection(
    conn_id: int,
    db: DbSession,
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
    try:
        db_connection_service.update_connection(
            db, conn_id, name, host, port, service_name,
            connect_identifier_type, server_mode, username, new_password,
            max_concurrent_sessions, query_timeout_sec,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/admin/connections", status_code=303)

@router.post("/{conn_id}/test", response_class=HTMLResponse)
def test_connection(conn_id: int, db: DbSession):
    try:
        ms = db_connection_service.test_connection(db, conn_id)
        return HTMLResponse(f'<span class="badge bg-success-lt">OK ({ms} мс)</span>')
    except LookupError as exc:
        return HTMLResponse(f'<span class="badge bg-danger-lt">{exc}</span>')
    except Exception as exc:
        err_msg = str(exc)[:140]
        return HTMLResponse(f'<span class="badge bg-danger-lt" title="{err_msg}">Ошибка: {err_msg}</span>')

@router.post("/{conn_id}/delete")
def delete_connection(conn_id: int, db: DbSession):
    try:
        db_connection_service.delete_connection(db, conn_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(url="/admin/connections", status_code=303)