from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.config import settings
from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.services import auth_service

router = APIRouter(tags=["auth"])

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "auth/login.html")

@router.post("/login")
def login_submit(
    request: Request,
    db: DbSession,
    username: str = Form(...),
    password: str = Form(...),
):
    try:
        token = auth_service.login_or_register(db, username, password)
    except auth_service.AuthError as exc:
        return templates.TemplateResponse(request, "auth/login.html", {"error": str(exc)}, status_code=400)

    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        key="etl_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * settings.SESSION_EXPIRE_HOURS,
    )
    return response

@router.post("/logout")
def logout(request: Request, db: DbSession):
    auth_service.logout_session(db, request.cookies.get("etl_session"))
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("etl_session")
    return response