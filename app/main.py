from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.config import settings
from app.database import DbSession, engine, session_maker
from app.dependencies import CurrentUser, NotAuthenticatedException
from app.enums import DEFAULT_ROLES_META, SystemRole
from app.models import Base, Folder, Role, User
from app.routers import (
    admin_connections,
    admin_pipelines,
    admin_sources,
    admin_users,
    auth,
    dictionaries,
    folders,
    pipelines_run,
)
from app.routers.folders import build_folder_tree
from app.security import hash_password

def init_default_roles_and_admin() -> None:
    Base.metadata.create_all(bind=engine)
    with session_maker() as db:
        for role_code, (name, desc) in DEFAULT_ROLES_META.items():
            if not db.scalar(select(Role).where(Role.code == role_code)):
                db.add(Role(code=role_code, name=name, description=desc))
        db.commit()

        if not db.scalar(select(User).where(User.username == settings.INITIAL_ADMIN_USER)):
            admin_role = db.scalar(select(Role).where(Role.code == SystemRole.ADMIN))
            admin_user = User(
                username=settings.INITIAL_ADMIN_USER,
                full_name="Системный администратор",
                hashed_password=hash_password(settings.INITIAL_ADMIN_PASSWORD),
                roles=[admin_role] if admin_role else [],
            )
            db.add(admin_user)
            db.commit()

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_default_roles_and_admin()
    yield

app = FastAPI(title="ETL & Data Pipeline Portal", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

@app.exception_handler(NotAuthenticatedException)
def auth_exception_handler(request: Request, exc: NotAuthenticatedException):
    return RedirectResponse(url="/login", status_code=303)

app.include_router(auth.router)
app.include_router(admin_users.router)
app.include_router(folders.router)
app.include_router(dictionaries.router)
app.include_router(admin_sources.router)
app.include_router(admin_pipelines.router)
app.include_router(admin_connections.router)
app.include_router(pipelines_run.router)

@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: DbSession, user: CurrentUser):
    all_folders = list(db.scalars(select(Folder).order_by(Folder.sort_order, Folder.name)).all())
    tree = build_folder_tree(all_folders, user)
    return templates.TemplateResponse(request, "index.html", {"user": user, "tree": tree})