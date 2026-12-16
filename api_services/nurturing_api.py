import json
import logging
import uuid
import os
import copy
from typing import Optional, Any
from fastapi import HTTPException
from datetime import datetime, timezone

from utils.lead_state import LeadStateManager
from utils.timer import timeit
from utils.security_patterns import handle_agent_error
from utils.nurturing_utils import (
    get_nurturing_agent, get_email_nurturing_agent, get_engagement_agent,
    get_lead_interactions, save_lead_interaction, get_lead_profile
)
from models.nurturing_api import ChatRequest
from fastapi import BackgroundTasks
from communication_framework import channel_manager

logger = logging.getLogger(__name__)

# Global State Manager for Conversation History
state_manager = LeadStateManager()

class NurturingService:
    @staticmethod
    async def get_greeting(email: str):
        try:
            # 1. Check Cache
            cache_key = f"api_cache:greeting:{email.strip().lower()}"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            import json
            profile_ctx = get_lead_profile(email)
            personal_info = profile_ctx.get("personal_information", {})
            travel_prof = profile_ctx.get("travel_profile", {})
            active_trip = travel_prof.get("active_trip", {})
            
            first_name = personal_info.get("first_name", "Guest")
            
            # Simple time calc
            current_hour = datetime.now().hour
            if current_hour < 12:
                time_of_day = "morning"
            elif 12 <= current_hour < 18:
                time_of_day = "afternoon"
            else:
                time_of_day = "evening"
                
            # Lightweight fast LLM invocation
            prompt = f"""You are an elite Luxury Travel Concierge.
Generate a short, elegant, and highly personalized welcome message (1-2 sentences maximum).

Context:
- User Name: {first_name}
- Time of Day: {time_of_day}
- Personal Information: {json.dumps(personal_info)}
- Active Trip Context: {json.dumps(active_trip)}

Guidelines:
1. Warmly greet the user based on the time of day and their name.
2. If the 'Active Trip Context' contains ANY meaningful preferences (like a destination, occasion, or style), briefly acknowledge what they were last looking into and politely ask if they would like to continue planning that specific trip or start a new journey.
3. If the 'Active Trip Context' is entirely empty, simply ask how you can assist them in crafting their next luxury journey today.
4. Do NOT dump raw JSON. Keep the tone refined, exquisite, and completely human.
"""
            from utils.genai_services import llm
            from langchain_core.messages import SystemMessage
            response = llm.invoke([SystemMessage(content=prompt)])
            greeting_msg = response.content
        except Exception as e:
            logger.warning(f"Failed to generate dynamic greeting: {e}")
            # Fallback to hardcoded safe string so it never crashes
            greeting_msg = f"Good morning! How may I assist you with your luxury travel plans today?"

        result = {
            "status": "success",
            "lead_email": email,
            "greeting": greeting_msg
        }
        
        # 2. Store in Cache (1 hour TTL)
        state_manager.set(cache_key, result, ttl=3600)
        return result

    @staticmethod
    async def process_email_core(email: str, message: str, subject: str = "Re: Your Custom Journey"):
        agent = get_email_nurturing_agent(email)
        lead_state = state_manager.get_lead_state(email) or {}
        
        history = lead_state.get("conversations_email")
        if history is None:
            history = get_lead_interactions(email, "email", limit=20)
            lead_state["conversations_email"] = history
            
        profile_ctx = get_lead_profile(email)
        
        profile_summary = (
            f"CURRENT LEAD KNOWLEDGE (Do not ask for info already known):\n"
            f"{json.dumps(profile_ctx)}\n"
        )

        recent_history_str = ""
        if history:
            recent = history[-5:]
            recent_history_str = "Recent Interaction History:\n" + "\n".join([f"{m['role'].upper()}: {m['content']}" for m in recent])
        
        full_input = (
            f"LEAD EMAIL: {email}\n"
            f"{profile_summary}\n"
            f"{recent_history_str}\n"
            f"SUBJECT (EMAILED): {subject}\n"
            f"USER MESSAGE (EMAILED): {message}"
        )
        
        detailed_result = agent.run_detailed(full_input)
        
        if "error" in detailed_result:
            security_result = handle_agent_error(detailed_result["error"])
            if security_result:
                return security_result
            raise Exception(detailed_result["error"])

        final_message = ""
        plans_html = ""
        if "messages" in detailed_result:
            from langchain_core.messages import AIMessage, ToolMessage
            for msg in detailed_result["messages"]:
                if isinstance(msg, ToolMessage) and getattr(msg, "name", None) == "RecommendPlans":
                    try:
                        res_data = json.loads(msg.content)
                        items = res_data.get("tool_output") or []
                        for item in items[:2]:
                            item_data = item.get("item_data", {})
                            package = item_data.get("package_name") or item_data.get("destination", "Bespoke Journey")
                            image = item_data.get("image", "")
                            link = item_data.get("plan_information", "#")
                            
                            if image:
                                plans_html += f"<div style='margin-top:20px; padding:15px; border:1px solid #EAEAEA; border-radius:8px;'><img src='{image}' style='width:100%; max-width:600px; border-radius:8px;' /><h3 style='margin:12px 0 8px 0; font-family:Georgia, serif; color:#1a1a1a;'>{package}</h3><a href='{link}' style='color:#c9a050; font-weight:bold; text-decoration:none;'>View Full Itinerary</a></div>"
                    except:
                        pass
                elif isinstance(msg, AIMessage) and msg.content:
                    final_message = msg.content
        else:
            final_message = detailed_result.get("final_response", "Email replied via EmailReplyTool.")

        if plans_html:
            final_message += plans_html

        history.append({"role": "user", "content": message})
        history.append({"role": "system", "content": final_message})
        
        if len(history) > 20:
            history = history[-20:]
            
        lead_state["conversations_email"] = history
        state_manager.set_lead_state(email, lead_state)
        
        # 6. Save Interaction
        save_lead_interaction(email, "email", message, final_message)

        # 7. Dispatch via Channel Framework
        channel_manager.send(
            channel_type="email",
            message=final_message,
            recipient_id=email,
            context={"subject": subject}
        )

        return {
            "status": "success",
            "lead_email": email,
            "message": "Email processed and replied.",
            "details": detailed_result
        }

    @staticmethod
    async def chat(request: ChatRequest, background_tasks: BackgroundTasks):

        # 1. Get State
        lead_state = state_manager.get_lead_state(request.email) or {}

        # 2. Handle Session ID (Sticky Sessions)
        session_id = request.session_id
        if not session_id or session_id == "string":
            # Resume existing session from cache or generate new
            session_id = lead_state.get("current_session_id") or str(uuid.uuid4())
            lead_state["current_session_id"] = session_id
            state_manager.set_lead_state(request.email, lead_state)
        
        session_history_key = f"conversations_chat_{session_id}"
        history = lead_state.get(session_history_key)
        if history is None:
            history = get_lead_interactions(request.email, "chat", limit=30, session_id=session_id)
            lead_state[session_history_key] = history
        
        # 2. Get Agent
        agent = get_nurturing_agent(request.email)
        
        # 3. Construct Input
        profile_ctx = get_lead_profile(request.email)
        # with open("profile_ctx.json", "w") as f:
        #     json.dump(profile_ctx, f,indent=4)

        profile_summary = (
            f"CURRENT LEAD KNOWLEDGE\n"
            f"{json.dumps(profile_ctx)}\n"
        )

        recent_history_str = ""
        if history:
            recent = history[-5:]
            recent_history_str = "Recent Interaction History:\n" + "\n".join([f"{m['role'].upper()}: {m['content']}" for m in recent])

        full_input = (
            f"LEAD EMAIL: {request.email}\n"
            f"{profile_summary}\n"
            f"{recent_history_str}\n"
            f"USER MESSAGE: {request.message}"
        )
        
        # 4. Execute
        response = agent.run(full_input)
        
        # 5. Update History
        history.append({"role": "user", "content": request.message})
        history.append({"role": "assistant", "content": response})
        
        if len(history) > 20:
            history = history[-20:]
            
        lead_state[session_history_key] = history
        state_manager.set_lead_state(request.email, lead_state)
        
        # Save Interaction
        if background_tasks:
            background_tasks.add_task(save_lead_interaction, request.email, "chat", request.message, response, session_id)
        else:
            save_lead_interaction(request.email, "chat", request.message, response, session_id)
        
        # 6. Dispatch via Channel Framework
        channel_manager.send(
            channel_type="chat",
            message=response,
            recipient_id=request.email,
            context={"session_id": session_id}
        )

        return {
            "status": "success",
            "lead_email": request.email,
            "response": response,
            "session_id": session_id
        }

    @staticmethod
    @timeit(step_name="Nurturing Orchestrate API", timing_type="Run")
    async def orchestrate(request: ChatRequest, background_tasks: BackgroundTasks):
        lead_state = state_manager.get_lead_state(request.email) or {}
        
        # 1. Fetch Aggregated Profile (Source of Truth)
        profile_ctx = get_lead_profile(request.email)
        travel_ctx = profile_ctx.get("travel_profile", {})
        
        # 2. Extract context from travel profile instead of message history
        active_trip = travel_ctx.get("active_trip", {})
        next_steps = travel_ctx.get("steps", [])[-3:]
        
        # Build synthetic history/context string
        recent_history_str = "Recent Travel Context:\n"
        if active_trip:
            recent_history_str += f"- Active Trip: {json.dumps(active_trip)}\n"
        if next_steps:
            recent_history_str += f"- Planned Next Steps: {', '.join(next_steps)}\n"
        
        # Prepare schemas and knowledge
        profile_summary = (
            f"CURRENT LEAD KNOWLEDGE (Do not ask for info already known):\n"
            f"{json.dumps(profile_ctx)}\n"
        )
        
        agent = get_nurturing_agent(request.email)
        
        # 3. Handle persistent history for internal state
        history = lead_state.get("conversations_orchestrate") or []
        
        full_input = (
            f"LEAD EMAIL: {request.email}\n"
            f"{profile_summary}\n"
            f"{recent_history_str}\n"
            f"USER MESSAGE: {request.message}"
        )
        detailed_result = agent.run_detailed(full_input)
        
        if "error" in detailed_result:
             raise HTTPException(status_code=500, detail=detailed_result["error"])

        tool_results = []
        final_message = ""

        if "messages" in detailed_result:
            from langchain_core.messages import ToolMessage, AIMessage
            for msg in detailed_result["messages"]:
                if isinstance(msg, ToolMessage):
                    try:
                        tool_results.append({
                            "tool": getattr(msg, "name", "unknown_tool"),
                            "output": json.loads(msg.content) if isinstance(msg.content, str) and msg.content.startswith('{') else msg.content
                        })
                    except:
                        tool_results.append({"tool": getattr(msg, "name", "unknown_tool"), "output": msg.content})
                elif isinstance(msg, AIMessage) and msg.content:
                    final_message = msg.content
        else:
            tool_results = detailed_result.get("tool_results", [])
            final_message = detailed_result.get("final_response", "")

        history.append({"role": "user", "content": request.message})
        history.append({"role": "assistant", "content": final_message})
        
        if len(history) > 20:
            history = history[-20:]
            
        lead_state["conversations_orchestrate"] = history
        state_manager.set_lead_state(request.email, lead_state)
        
        if background_tasks:
            background_tasks.add_task(save_lead_interaction, request.email, "orchestrate", request.message, final_message, request.session_id)
        else:
            save_lead_interaction(request.email, "orchestrate", request.message, final_message, request.session_id)

        lead_profile = {}
        try:
            lead_profile = state_manager.get_lead_state(request.email) or {}
        except Exception as e:
            logger.warning(f"Failed to fetch lead profile for orchestration output: {e}")

        return {
            "status": "success",
            "lead_email": request.email,
            "orchestration_data": {
                "tool_executions": tool_results,
                "agent_message": final_message,
                "nurturing_recommendation": final_message,
                "current_profile": lead_profile
            },
            "timestamp": datetime.now().isoformat()
        }

    @staticmethod
    async def analyze_engagement(email: str):
        try:
            agent = get_engagement_agent(email)
            result = agent.run_detailed({"email": email})
            
            if "error" in result:
                 raise HTTPException(status_code=500, detail=result["error"])
                 
            engagement_data = {}
            if "tool_results" in result:
                engagement_data = result["tool_results"][0].get("output", {})
            
            return {
                "status": "success",
                "lead_email": email,
                "engagement_analysis": engagement_data,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            logger.exception(f"Engagement analysis failed for {email}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_conversation_html(email: str, session_id: str):
        """
        Fetches conversation from lead_interactions and converts it into a premium HTML UI.
        """
        try:
            email = email.strip().lower()
            # 1. Check Cache
            cache_key = f"api_cache:conv_html:{email}:{session_id}"
            cached_html = state_manager.get(cache_key)
            if cached_html:
                return cached_html

            from utils.nurturing_utils import get_lead_interactions
            # Fetch interactions for the session
            interactions = get_lead_interactions(email, "chat", limit=50, session_id=session_id)
            
            if not interactions:
                return "<html><body><div style='font-family: sans-serif; padding: 20px; text-align: center; color: #666;'>No conversation found for this session.</div></body></html>"

            # Generate message items
            initial_bot_msg = "Good morning, Sam. How may I assist you in crafting an exquisite luxury journey today?"
            
            message_items_html = f"""
            <div class="message-row system-row">
                <div class="icon-circle system-icon">
                    <svg viewBox="0 0 24 24" fill="white" style="width:18px;height:18px;"><path d="M20 12V10C20 5.58172 16.4183 2 12 2C7.58172 2 4 5.58172 4 10V12C2.89543 12 2 12.8954 2 14V16C2 17.1046 2.89543 18 4 18V20C4 21.1046 4.89543 22 6 22H18C19.1046 22 20 21.1046 20 20V18C21.1046 18 22 17.1046 22 16V14C22 12.8954 21.1046 12 20 12ZM7 11C7 10.4477 7.44772 10 8 10H16C16.5523 10 17 10.4477 17 11C17 11.5523 16.5523 12 16 12H8C7.44772 12 7 11.5523 7 11ZM12 19C10.3431 19 9 17.6569 9 16C9 14.3431 10.3431 13 12 13C13.6569 13 15 14.3431 15 16C15 17.6569 13.6569 19 12 19Z"/></svg>
                </div>
                <div class="message-bubble">
                    {initial_bot_msg}
                </div>
            </div>
            """
            for m in interactions:
                is_user = m['role'] == 'user'
                row_class = "user-row" if is_user else "system-row"
                icon_class = "user-icon" if is_user else "system-icon"
                
                if is_user:
                    icon_content = "U"
                else:
                    icon_content = '<svg viewBox="0 0 24 24" fill="white" style="width:18px;height:18px;"><path d="M20 12V10C20 5.58172 16.4183 2 12 2C7.58172 2 4 5.58172 4 10V12C2.89543 12 2 12.8954 2 14V16C2 17.1046 2.89543 18 4 18V20C4 21.1046 4.89543 22 6 22H18C19.1046 22 20 21.1046 20 20V18C21.1046 18 22 17.1046 22 16V14C22 12.8954 21.1046 12 20 12ZM7 11C7 10.4477 7.44772 10 8 10H16C16.5523 10 17 10.4477 17 11C17 11.5523 16.5523 12 16 12H8C7.44772 12 7 11.5523 7 11ZM12 19C10.3431 19 9 17.6569 9 16C9 14.3431 10.3431 13 12 13C13.6569 13 15 14.3431 15 16C15 17.6569 13.6569 19 12 19Z"/></svg>'
                
                import re
                content = re.sub(r'\n+', '<br>', m['content'])
                
                message_items_html += f"""
                <div class="message-row {row_class}">
                    <div class="icon-circle {icon_class}">
                        {icon_content}
                    </div>
                    <div class="message-bubble">
                        {content}
                    </div>
                </div>
                """

            html_template = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Premium Travel Concierge</title>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600&display=swap" rel="stylesheet">
    <style>
        :root {{
            --sidebar-bg: #1e2640;
            --main-bg: #ffffff;
            --text-primary: #111827;
            --text-secondary: #6b7280;
            --blue-primary: #3b82f6;
            --border-color: #e5e7eb;
            --sidebar-text: #9ca3af;
        }}

        * {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'Outfit', sans-serif;
        }}

        body, html {{
            height: 100%;
            background-color: var(--main-bg);
            color: var(--text-primary);
            overflow: hidden;
        }}

        .layout {{
            display: flex;
            height: 100vh;
            width: 100vw;
        }}

        /* Sidebar */
        .sidebar {{
            width: 260px;
            background-color: var(--sidebar-bg);
            color: white;
            padding: 24px 16px;
            display: flex;
            flex-direction: column;
            flex-shrink: 0;
        }}

        .sidebar-header {{
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 32px;
        }}

        .sidebar-header h1 {{
            font-size: 16px;
            font-weight: 600;
        }}

        .new-chat-btn {{
            background-color: var(--blue-primary);
            color: white;
            border: none;
            border-radius: 8px;
            padding: 12px;
            font-weight: 500;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            margin-bottom: 40px;
            cursor: pointer;
        }}

        .recent-chats-label {{
            color: var(--sidebar-text);
            text-transform: uppercase;
            font-size: 12px;
            font-weight: 600;
            letter-spacing: 0.5px;
            margin-bottom: 8px;
        }}

        .no-chats {{
            color: var(--sidebar-text);
            font-size: 14px;
        }}

        /* Main Content */
        .main-content {{
            flex: 1;
            display: flex;
            flex-direction: column;
            position: relative;
            background-color: white;
        }}

        .header {{
            padding: 16px 24px;
            display: flex;
            justify-content: flex-end;
            align-items: center;
            gap: 16px;
            border-bottom: 1px solid transparent;
        }}

        .nav-pills {{
            background-color: #f3f4f6;
            padding: 4px;
            border-radius: 12px;
            display: flex;
            gap: 4px;
        }}

        .pill {{
            padding: 6px 16px;
            border-radius: 8px;
            font-size: 14px;
            font-weight: 500;
            cursor: pointer;
        }}

        .pill.active {{
            background-color: white;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
            color: var(--text-primary);
        }}

        .pill:not(.active) {{
            color: var(--text-secondary);
        }}

        .profile-icon {{
            width: 36px;
            height: 36px;
            background-color: #4b5563;
            color: white;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 600;
            font-size: 14px;
        }}

        /* Chat Area */
        .chat-area {{
            flex: 1;
            overflow-y: auto;
            padding: 20px 10%;
            display: flex;
            flex-direction: column;
            gap: 24px;
        }}

        .message-row {{
            display: flex;
            gap: 16px;
            width: 100%;
        }}

        .message-row.user-row {{
            flex-direction: row-reverse;
        }}

        .icon-circle {{
            width: 32px;
            height: 32px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            font-size: 14px;
            font-weight: 600;
        }}

        .system-icon {{
            background-color: var(--blue-primary);
            color: white;
        }}

        .user-icon {{
            background-color: #6b7280;
            color: white;
        }}

        .message-bubble {{
            background-color: white;
            border: 1px solid var(--border-color);
            border-radius: 16px;
            padding: 16px 20px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);
            font-size: 15px;
            line-height: 1.6;
            color: #374151;
            max-width: 80%;
        }}

        .system-row .message-bubble {{
            border-top-left-radius: 4px;
        }}

        .user-row .message-bubble {{
            background-color: #f9fafb;
            border-top-right-radius: 4px;
        }}

        /* Footer Input */
        .footer {{
            padding: 24px 10%;
            background-color: white;
        }}

        .input-container {{
            border: 1px solid var(--border-color);
            border-radius: 30px;
            padding: 8px 16px;
            display: flex;
            align-items: center;
            gap: 12px;
            background-color: white;
            box-shadow: 0 1px 2px rgba(0,0,0,0.05);
        }}

        .input-placeholder {{
            flex: 1;
            color: #9ca3af;
            font-size: 15px;
        }}

        .send-btn {{
            width: 36px;
            height: 36px;
            background-color: #93c5fd;
            color: white;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
        }}

        svg {{
            width: 20px;
            height: 20px;
        }}

        .sidebar-logo-icon {{
            width: 24px;
            height: 24px;
            background-color: var(--blue-primary);
            border-radius: 6px;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
    </style>
</head>
<body>
    <div class="layout">
        <!-- Sidebar -->
        <div class="sidebar">
            <div class="sidebar-header">
                <div class="sidebar-logo-icon">
                    <svg viewBox="0 0 24 24" fill="white" style="width:16px;height:16px;"><path d="M20 12V10C20 5.58172 16.4183 2 12 2C7.58172 2 4 5.58172 4 10V12C2.89543 12 2 12.8954 2 14V16C2 17.1046 2.89543 18 4 18V20C4 21.1046 4.89543 22 6 22H18C19.1046 22 20 21.1046 20 20V18C21.1046 18 22 17.1046 22 16V14C22 12.8954 21.1046 12 20 12ZM12 19C10.3431 19 9 17.6569 9 16C9 14.3431 10.3431 13 12 13C13.6569 13 15 14.3431 15 16C15 17.6569 13.6569 19 12 19Z"/></svg>
                </div>
                <h1>Premium Travel Concierge</h1>
            </div>
            <button class="new-chat-btn">
                <span style="font-size:18px;margin-right:4px;">+</span> New chat
            </button>
            <div class="recent-chats-label">RECENT CHATS</div>
            <div class="no-chats">No chats found</div>
        </div>

        <!-- Main -->
        <div class="main-content">
            <div class="header">
                <div class="nav-pills">
                    <div class="pill active">Chat</div>
                    <div class="pill">Email</div>
                    <div class="pill">Call</div>
                </div>
                <div class="profile-icon">K</div>
            </div>

            <div class="chat-area">
                {message_items_html}
            </div>

            <div class="footer">
                <div class="input-container">
                    <svg style="color: #9ca3af;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/></svg>
                    <div class="input-placeholder">Type your question here...</div>
                    <div class="send-btn">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="width:16px;height:16px;transform:rotate(45deg);margin-left:-2px;margin-top:-2px;"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>
                    </div>
                </div>
            </div>
        </div>
    </div>
</body>
</html>
"""
            # 2. Store in Cache
            state_manager.set(cache_key, html_template, ttl=600)
            return html_template
        except Exception as e:
            logger.exception(f"Failed to generate conversation HTML: {e}")
            return f"<html><body><div style='color:red;'>Error generating conversation view: {str(e)}</div></body></html>"

    @staticmethod
    async def process_whatsapp_core(phone_number: str, message: str):
        """
        Processes an incoming WhatsApp message and replies via WhatsApp adapter.
        """
        email = f"{phone_number}@whatsapp.mock" 
        
        agent = get_nurturing_agent(email)
        lead_state = state_manager.get_lead_state(email) or {}
        
        history = lead_state.get("conversations_whatsapp")
        if history is None:
            history = get_lead_interactions(email, "whatsapp", limit=20)
            lead_state["conversations_whatsapp"] = history
            
        profile_ctx = get_lead_profile(email)
        
        profile_summary = (
            f"CURRENT LEAD KNOWLEDGE:\n"
            f"{json.dumps(profile_ctx)}\n"
        )

        recent_history_str = ""
        if history:
            recent = history[-5:]
            recent_history_str = "Recent Interaction History:\n" + "\n".join([f"{m['role'].upper()}: {m['content']}" for m in recent])
        
        full_input = (
            f"LEAD CHANNEL: WhatsApp\n"
            f"LEAD IDENTIFIER: {phone_number}\n"
            f"{profile_summary}\n"
            f"{recent_history_str}\n"
            f"USER MESSAGE: {message}"
        )
        
        response = agent.run(full_input)
        
        # Update History
        history.append({"role": "user", "content": message})
        history.append({"role": "assistant", "content": response})
        
        if len(history) > 20:
            history = history[-20:]
            
        lead_state["conversations_whatsapp"] = history
        state_manager.set_lead_state(email, lead_state)
        
        # Save Interaction
        save_lead_interaction(email, "whatsapp", message, response)

        # Dispatch via Channel Framework
        channel_manager.send(
            channel_type="whatsapp",
            message=response,
            recipient_id=phone_number
        )

        return {
            "status": "success",
            "lead_id": phone_number,
            "response": response
        }
