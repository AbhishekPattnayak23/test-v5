import os
from fastapi import APIRouter, Depends
from data_connectors.mongo_service import MongoDBService
from dotenv import load_dotenv
from fastapi.security import OAuth2PasswordRequestForm
from models.user_login import UserCreate
from utils.user_login import get_current_user
from api_services.user_login import UserLoginService

load_dotenv()

router = APIRouter()

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

@router.post("/signup", response_model=dict)
async def signup(user: UserCreate, mongo_service: MongoDBService = Depends(get_mongo_service)):
    """ Creates a new user account """
    return await UserLoginService.signup(user.dict(), mongo_service)

@router.post("/login")
async def login(form_data: OAuth2PasswordRequestForm = Depends(), mongo_service: MongoDBService = Depends(get_mongo_service)):
    """ Authenticates a user and returns a JWT token """
    return await UserLoginService.login(form_data.username, form_data.password, mongo_service)

@router.get("/me")
async def read_users_me(current_user: dict = Depends(get_current_user)):
    """ Returns the current authenticated user profile """
    return await UserLoginService.get_me(current_user)
