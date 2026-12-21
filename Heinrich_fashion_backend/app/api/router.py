from fastapi import APIRouter
from app.catalog.router import router as catalog_router
from app.catalog.admin_router import router as admin_catalog_router
from app.checkout.router import router as checkout_router
from app.community.router import router as community_router
from app.operations.router import router as operations_router
from app.staff.router import router as staff_auth_router

api_router = APIRouter()
api_router.include_router(catalog_router)
api_router.include_router(admin_catalog_router)
api_router.include_router(checkout_router)
api_router.include_router(community_router)
api_router.include_router(operations_router)
api_router.include_router(staff_auth_router)

