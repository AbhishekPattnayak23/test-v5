from fastapi import APIRouter
from models.chat_api import ChatRequest
# from api_services.chat_api import ChatService

router = APIRouter()

# @router.post("/chat")
# async def chat_api(request: ChatRequest):
#     """
#     Direct endpoint for the ParallelAgent chat. 
#     Maintains a persistent agent instance per user email.
#     """
#     return await ChatService.run_chat(request.email, request.message)
