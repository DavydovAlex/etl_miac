from fastapi import APIRouter

from app.modules.pipelines.routers.admin_pipelines import router as admin_router
from app.modules.pipelines.routers.runs import router as runs_router

router = APIRouter()
router.include_router(admin_router)
router.include_router(runs_router)

__all__ = ["router"]