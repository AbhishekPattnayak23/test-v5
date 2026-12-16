import logging
from datetime import datetime
from fastapi import HTTPException, status
from data_connectors.mongo_service import MongoDBService
from utils.user_login import get_password_hash, verify_password, create_token, create_refresh_token

logger = logging.getLogger(__name__)

class UserLoginService:
    @staticmethod
    async def signup(user_data: dict, mongo_service: MongoDBService):
        username = user_data.get("username")
        email = user_data.get("email")
        password = user_data.get("password")
        
        existing_user = mongo_service.find_one(
            collection_name="users",
            query={
                "$or": [
                    {"username": username},
                    {"email": email}
                ]
            }
        )
        if existing_user:
            raise HTTPException(status_code=400, detail="Username or email already exists")
        
        hashed_password = get_password_hash(password)
        user_dict = {**user_data}
        user_dict["password"] = hashed_password
        user_dict["created_at"] = datetime.utcnow()
        
        mongo_service.insert_one("users", user_dict)
        return {"message": "User created successfully"}

    @staticmethod
    async def login(username: str, password: str, mongo_service: MongoDBService):
        user = mongo_service.find_one(
            collection_name="users",
            query={
                "$or": [
                    {"username": username},
                    {"email": username}
                ]
            }
        )
        if not user or not verify_password(password, user["password"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        access_token = create_token(data={"sub": user["username"]})
        refresh_token = create_refresh_token(data={"sub": user["username"]})
        return {
            "access_token": access_token, 
            "refresh_token": refresh_token,
            "token_type": "bearer", 
            "username": user["username"],
            "email": user["email"], 
            "user_id": str(user["_id"])
        }

    @staticmethod
    async def get_me(current_user: dict):
        # Already independent of models
        current_user.pop("password", None)
        if "_id" in current_user:
            current_user["_id"] = str(current_user["_id"])
        return current_user
