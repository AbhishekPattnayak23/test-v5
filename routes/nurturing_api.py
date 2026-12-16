import logging
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends
from fastapi.responses import HTMLResponse
from typing import Dict, Optional
import base64
from routes.lead_profile_apis import get_mongo_service
from api_services.lead_profile_apis import LeadProfileService

from models.nurturing_api import (
    ChatRequest, ChatResponse, EmailProcessingRequest
)
from api_services.nurturing_api import NurturingService
from utils.security_patterns import handle_agent_error
from utils.user_login import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter()

@router.post("/process_email")
async def process_email_api(request: EmailProcessingRequest, background_tasks: BackgroundTasks):
    """
    HTTP route — processes an incoming email and replies via EmailReplyTool.
    """
    try:
        # In the original code, this was called directly in the route, 
        # but the user's provided code also showed it as a potential background task.
        # Here we follow the logic from the prompt which calls it and returns the result.
        result = await NurturingService.process_email_core(request.email, request.message, request.subject)
        return result
    except Exception as e:
        logger.exception("Error in /nurturing/process_email API execution")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/greeting")
async def get_greeting_api(email: str):
    """
    Returns a dynamic zero-inference greeting message based on profile.
    """
    try:
        return await NurturingService.get_greeting(email)
    except Exception as e:
        logger.exception("Error in /nurturing/greeting API")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/chat", response_model=ChatResponse)
async def nurturing_chat_api(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    Unified Nurturing API that integrates Profiling and Intent tools using standard ReAct Agent.
    """
    try:
        return await NurturingService.chat(request, background_tasks)
    except Exception as e:
        security_result = handle_agent_error(e)
        if security_result:
            return security_result
            
        logger.exception("Error in /nurturing/chat API execution")
        raise HTTPException(status_code=500, detail=str(e))
 


@router.post("/orchestrate")
async def nurturing_orchestrate_api(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    Structured Nurturing API for external orchestrators.
    """
    try:
        return await NurturingService.orchestrate(request, background_tasks)
    except Exception as e:
        security_result = handle_agent_error(e)
        if security_result:
            return security_result
            
        logger.exception("Error in /nurturing/orchestrate API execution")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/analyze_engagement")
async def analyze_engagement_api(request: Dict[str, str]):
    """
    Separate agent endpoint to analyze lead engagement based on interaction history.
    """
    email = request.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Email is required")
    return await NurturingService.analyze_engagement(email)

@router.get("/chatbot")
async def get_chatbot_ui(email: str = ""):
    """
    Serves the premium UI from index.html that hits the /chat endpoint.
    """
    html_content = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Premium Travel Nurturing Assistant</title>
        <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600&display=swap" rel="stylesheet">
        <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
        <style>
            :root {{
                --primary: #1a1a1a;
                --secondary: #c9a050; /* Luxury Gold */
                --bg: #f8f9fa;
                --white: #ffffff;
                --text: #333333;
                --glass: rgba(255, 255, 255, 0.8);
            }}

            * {{
                box-sizing: border-box;
                margin: 0;
                padding: 0;
                font-family: 'Outfit', sans-serif;
            }}

            body {{
                background: var(--bg);
                background-image: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
                height: 100vh;
                display: flex;
                justify-content: center;
                align-items: center;
            }}

            .chat-container {{
                width: 90%;
                max-width: 500px;
                height: 85vh;
                background: var(--glass);
                backdrop-filter: blur(10px);
                border-radius: 24px;
                box-shadow: 0 20px 50px rgba(0, 0, 0, 0.1);
                display: flex;
                flex-direction: column;
                overflow: hidden;
                border: 1px solid rgba(255, 255, 255, 0.3);
            }}

            .chat-header {{
                padding: 24px;
                background: var(--primary);
                color: var(--secondary);
                text-align: center;
                border-bottom: 2px solid var(--secondary);
            }}

            .chat-header h1 {{
                font-size: 1.2rem;
                letter-spacing: 2px;
                text-transform: uppercase;
            }}

            .chat-header p {{
                font-size: 0.8rem;
                opacity: 0.8;
                color: white;
                margin-top: 4px;
            }}

            .chat-messages {{
                flex: 1;
                padding: 20px;
                overflow-y: auto;
                display: flex;
                flex-direction: column;
                gap: 16px;
            }}

            .message {{
                max-width: 85%;
                padding: 12px 18px;
                border-radius: 18px;
                font-size: 0.95rem;
                line-height: 1.5;
                position: relative;
                animation: fadeIn 0.3s ease;
            }}

            @keyframes fadeIn {{
                from {{ opacity: 0; transform: translateY(10px); }}
                to {{ opacity: 1; transform: translateY(0); }}
            }}

            .message.bot {{
                align-self: flex-start;
                background: var(--white);
                color: var(--text);
                border-bottom-left-radius: 4px;
                box-shadow: 0 4px 15px rgba(0, 0, 0, 0.05);
            }}

            /* Markdown styling for bot messages */
            .message.bot ul, .message.bot ol {{ padding-left: 20px; margin: 10px 0; }}
            .message.bot p {{ margin-bottom: 8px; }}
            .message.bot p:last-child {{ margin-bottom: 0; }}

            .message.user {{
                align-self: flex-end;
                background: var(--secondary);
                color: var(--primary);
                font-weight: 500;
                border-bottom-right-radius: 4px;
            }}

            .chat-input-area {{
                padding: 20px;
                background: var(--white);
                display: flex;
                flex-direction: column;
                gap: 12px;
                border-top: 1px solid #eee;
            }}

            .input-row {{
                display: flex;
                gap: 10px;
            }}

            input {{
                flex: 1;
                padding: 12px 16px;
                border: 1px solid #ddd;
                border-radius: 12px;
                outline: none;
                transition: border 0.3s;
                font-size: 14px;
            }}

            input:focus {{ border-color: var(--secondary); }}

            button {{
                background: var(--primary);
                color: var(--secondary);
                border: none;
                padding: 0 24px;
                border-radius: 12px;
                cursor: pointer;
                font-weight: 600;
                transition: all 0.3s;
            }}

            button:hover {{ background: #333; transform: translateY(-2px); }}
            button:active {{ transform: translateY(0); }}

            .typing-indicator {{
                display: none;
                padding: 12px 18px;
                background: var(--white);
                border-radius: 18px;
                border-bottom-left-radius: 4px;
                align-self: flex-start;
                box-shadow: 0 4px 15px rgba(0, 0, 0, 0.05);
                width: fit-content;
                margin-bottom: 8px;
            }}

            .dot {{
                height: 8px;
                width: 8px;
                background: var(--secondary);
                border-radius: 50%;
                display: inline-block;
                margin-right: 4px;
                animation: dotBounce 1.4s infinite ease-in-out both;
            }}

            .dot:nth-child(1) {{ animation-delay: -0.32s; }}
            .dot:nth-child(2) {{ animation-delay: -0.16s; }}

            @keyframes dotBounce {{
                0%, 80%, 100% {{ transform: scale(0); opacity: 0.3; }}
                40% {{ transform: scale(1); opacity: 1; }}
            }}

            .chat-messages::-webkit-scrollbar {{ width: 6px; }}
            .chat-messages::-webkit-scrollbar-thumb {{ background: rgba(0, 0, 0, 0.1); border-radius: 10px; }}
        </style>
    </head>
    <body>
        <div class="chat-container">
            <div class="chat-header">
                <h1>NurtureAI</h1>
                <p>Premium Travel Concierge</p>
                <div id="sessionDisplay" style="font-size: 0.7rem; color: var(--secondary); margin-top: 8px; font-weight: 300; opacity: 0.7;">Session: Initializing...</div>
            </div>
            <div class="chat-messages" id="chatMessages">
                <div class="message bot">
                    Welcome to NurtureAI. How may I assist with your next luxury journey today?
                </div>
                <!-- Dynamic Typing Indicator -->
                <div class="typing-indicator" id="typingIndicator">
                    <div class="dot"></div>
                    <div class="dot"></div>
                    <div class="dot"></div>
                </div>
            </div>
            <div class="chat-input-area">
                <input type="email" id="userEmail" placeholder="Lead Email" value="{email}">
                <div class="input-row">
                    <input type="text" id="userInput" placeholder="Ask about travel, visa or weather...">
                    <button onclick="sendMessage()">SEND</button>
                </div>
            </div>
        </div>

        <script>
            const chatMessages = document.getElementById('chatMessages');
            const userInput = document.getElementById('userInput');
            const userEmail = document.getElementById('userEmail');
            const typingIndicator = document.getElementById('typingIndicator');
            
            let currentSessionId = null;

            async function sendMessage() {{
                const message = userInput.value.trim();
                const email = userEmail.value.trim();

                if (!message || !email) return;

                appendMessage(message, 'user');
                userInput.value = '';

                // Show typing indicator
                chatMessages.appendChild(typingIndicator);
                typingIndicator.style.display = 'block';
                chatMessages.scrollTop = chatMessages.scrollHeight;

                try {{
                    const response = await fetch('/chat', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ email: email, message: message, session_id: currentSessionId }})
                    }});

                    const data = await response.json();

                    if (data.status === 'success') {{
                        currentSessionId = data.session_id;
                        document.getElementById('sessionDisplay').innerText = `Session: ${data.session_id}`;
                        appendMessage(data.response, 'bot');
                    }} else if (data.status === 'security_violation') {{
                        appendMessage('⚠️ ' + data.message, 'bot');
                    }} else {{
                        appendMessage('Notice: The request could not be completed as specified.', 'bot');
                    }}
                }} catch (error) {{
                    appendMessage('Connection Error: Please ensure the service is online.', 'bot');
                }} finally {{
                    typingIndicator.style.display = 'none';
                }}
            }}

            function appendMessage(text, side) {{
                const div = document.createElement('div');
                div.className = `message ${{side}}`;
                
                if (side === 'bot' && window.marked) {{
                    div.innerHTML = marked.parse(text);
                }} else {{
                    div.innerText = text;
                }}
                
                chatMessages.appendChild(div);
                chatMessages.scrollTop = chatMessages.scrollHeight;
            }}

            userInput.addEventListener('keypress', (e) => {{
                if (e.key === 'Enter') sendMessage();
            }});
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html_content)

@router.get("/conversation_html", response_class=HTMLResponse)
async def get_conversation_html_api(email: str, session_id: str):
    """
    Returns the premium conversation UI for a specific email and session.
    """
    try:
        return await NurturingService.get_conversation_html(email, session_id)
    except Exception as e:
        logger.exception("Error in /nurturing/conversation_html API")
        raise HTTPException(status_code=500, detail=str(e))
