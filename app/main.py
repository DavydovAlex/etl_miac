from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

# Регистрируем все модели до вызова create_all
import app.modules.auth.models  # noqa: F401
import app.modules.datasets.models  # noqa: F401
import app.modules.folders.models  # noqa: F401
import app.modules.pipelines.models  # noqa: F401

from app.core.database import Base, DbSession, engine, session_maker
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, NotAuthenticatedException
from app.modules.auth.routers import router as auth_router
from app.modules.auth.services import role_service
from app.modules.datasets.routers import router as datasets_router
from app.modules.folders.enums import FolderScope
from app.modules.folders.router import router as folders_router
from app.modules.folders.services import folder_service
from app.modules.pipelines.routers import router as pipelines_router


def init_db_and_rbac() -> None:
    Base.metadata.create_all(bind=engine)
    with session_maker() as db:
        role_service.sync_default_rbac(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db_and_rbac()
    yield


app = FastAPI(title="ETL & Data Pipeline Portal", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.exception_handler(NotAuthenticatedException)
def auth_exception_handler(request: Request, exc: NotAuthenticatedException):
    return RedirectResponse(url="/login", status_code=303)


app.include_router(auth_router)
app.include_router(folders_router)
app.include_router(datasets_router)
app.include_router(pipelines_router)


@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: DbSession, user: CurrentUser):
    tree = folder_service.get_tree(db, scope=FolderScope.PIPELINES)
    return templates.TemplateResponse(request, "index.html", {"user": user, "tree": tree})
