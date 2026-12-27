from fastapi import APIRouter

from app.modules.datasets.routers.datasets import router as datasets_router
from app.modules.datasets.routers.db_connections import router as connections_router
from app.modules.datasets.routers.dictionaries import router as dictionaries_router

router = APIRouter()
router.include_router(connections_router)
router.include_router(datasets_router)
router.include_router(dictionaries_router)

__all__ = ["router"]