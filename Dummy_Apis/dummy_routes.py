from fastapi import APIRouter
from Dummy_Apis import dashboard_apis, leaddetails_apis, action_apis

dummy_router = APIRouter()

dummy_router.include_router(dashboard_apis.router)
dummy_router.include_router(leaddetails_apis.router)
dummy_router.include_router(action_apis.router)
