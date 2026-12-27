from fastapi import APIRouter

from app.modules.auth.routers.auth import router as login_router
from app.modules.auth.routers.roles import router as roles_router
from app.modules.auth.routers.users import router as users_router

router = APIRouter()
router.include_router(login_router)
router.include_router(users_router)
router.include_router(roles_router)

__all__ = ["router"]
