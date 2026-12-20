from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.config import settings
from app.database import DbSession
from app.enums import SystemRole
from app.models.auth import Role, User, UserSession
from app.security import create_user_session, hash_password, verify_password

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory="app/templates")

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html")

@router.post("/login")
def login_submit(
    request: Request,
    db: DbSession,
    username: str = Form(...),
    password: str = Form(...),
):
    clean_username = username.strip()
    user = db.scalar(select(User).where(User.username == clean_username))

    if user is None:
        # Пользователя нет — регистрируем нового с базовой ролью user
        if len(clean_username) < 3 or len(password) < 6:
            return templates.TemplateResponse(
                request,
                "login.html",
                {"error": "Для регистрации нового пользователя логин должен быть от 3 символов, а пароль — от 6"},
                status_code=400,
            )

        default_role = db.scalar(select(Role).where(Role.code == SystemRole.USER))
        user = User(
            username=clean_username,
            full_name=clean_username,
            hashed_password=hash_password(password),
            roles=[default_role] if default_role else [],
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        # Пользователь существует — проверяем активность и пароль
        if not user.is_active or not verify_password(password, user.hashed_password):
            return templates.TemplateResponse(
                request,
                "login.html",
                {"error": "Неверный логин, пароль или учетная запись отключена"},
                status_code=400,
            )

    token = create_user_session(db, user)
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
    token = request.cookies.get("etl_session")
    if token:
        sess = db.get(UserSession, token)
        if sess:
            db.delete(sess)
            db.commit()
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("etl_session")
    return response