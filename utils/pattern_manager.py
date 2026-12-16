import os
from typing import Dict, Any

def get_tool_definition(tool_name: str) -> Dict[Any, Any]:
    """Helper to rebuild the exact tool enterprise knowledge needed, preserving configuration."""
    base_tools = {
        "IntentUpdateTool": {
            "tool": "IntentUpdateTool",
            "function": "Captures and updates travel planning intent signals (destination, travel dates, budget, group size, duration, and journey stage). Calculates intent score (Low/Medium/High) to assess conversion readiness. Essential for understanding how close a lead is to booking.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_profile": "lead_profile"}]
                        }
                    }
                ],
                "enterprise_extraction_knowledge": [
                    {
                        "extraction_description": "Extracts destination, date, budget, and intent score from user message.",
                        "schema_type": "json",
                        "extraction_schema": "ai_core/optimized_lead_nurturing_tools/intent_agent/schemas/intent_extraction_schema.json"
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "Weights and categorical definitions for intent.",
                        "inference_values": {
                            "categorical": {
                                "destination": 0.3,
                                "start_date": 0.3,
                                "group_size": 0.1,
                                "budget": 0.2,
                                "duration_days": 0.1,
                                "stage": {
                                    "exploration": "General interest, queries about destinations or travel ideas.",
                                    "planning": "Specific interest, discussing dates, options, or itinerary details.",
                                    "negotiating": "Discussing price, inclusions, or asking for better deals/changes.",
                                    "decision": "Narrowing down options, finalizing preferences before booking.",
                                    "confirmed": "User has explicitly confirmed a plan or requested to book."
                                },
                                "intent_score": {
                                    "low": "Early interest, browsing phase, minimal specific data shared.",
                                    "medium": "Actively planning, has shared at least 2-3 fixed trip indicators.",
                                    "high": "High conversion intent, most indicators fixed, seeking confirmation."
                                }
                            }
                        }
                    }
                ]
            }
        },
        "PersonalInfoUpdateTool": {
            "tool": "PersonalInfoUpdateTool",
            "function": "Extracts and updates core personal information (first name, last name, phone, home location, marital status, gender). Builds the foundational lead profile that enables personalized communication and contextual understanding.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_profile": "lead_profile"}]
                        }
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "classes for field",
                        "inference_context": {
                            "context": "whenever this tools determined the field of occasion it should only consider these classes."
                        },
                        "inference_values": {
                            "categorical": {
                                "first_name": "",
                                "last_name": "",
                                "phone_number": "",
                                "location": "",
                                "martial_status": "",
                                "gender": ""
                            }
                        }
                    }
                ]
            }
        },
        "LifeEventsUpdateTool": {
            "tool": "LifeEventsUpdateTool",
            "function": "Identifies and tracks life events (birthday, anniversary, honeymoon, graduation, retirement) that signal travel motivation and timing. Critical for emotional personalization and identifying high-conversion moments.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_profile": "lead_profile"}]
                        }
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "classes for type",
                        "inference_context": {
                            "context": "whenever this tools determined the type of occasion it should only consider these classes."
                        },
                        "inference_values": {
                            "categorical": {
                                "birthday": "",
                                "anniversary": "",
                                "honeymoon": "",
                                "graduation": "",
                                "retirement": "",
                            }
                        }
                    }
                ]
            }
        },
        "PreferenceUpdateTool": {
            "tool": "PreferenceUpdateTool",
            "function": "Captures and updates core user preferences: flight class, accommodation type, communication channel, destination types (e.g., safari, beach, pleasant), travel style (e.g., adventure, luxury), and pace. Essential for building comprehensive behavioral profiles and enabling hyper-personalized recommendations.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_profile": "lead_profile"}]
                        }
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "classes for field",
                        "inference_context": {
                            "context": "whenever this tools determined the field of occasion it should only consider these classes."
                        },
                        "inference_values": {
                            "categorical": {
                                "flight_class": "",
                                "accommodation": "",
                                "communication_channel": "",
                                "destination_type": "e.g., Safari, Beach, City, Mountains, Historical, Pleasant",
                                "travel_style": "e.g., Adventure, Relaxation, Cultural, Luxury",
                                "pace": "e.g., Fast-paced, Relaxed, Mixed"
                            }
                        }
                    }
                ]
            }
        },
        "WebSearch": {
            "tool": "WebSearch",
            "function": "Performs real-time web searches to validate travel feasibility (visa requirements, processing times, weather conditions, local disruptions, airlines availability). Ensures recommendations are practical and timely.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "external",
                        "configuration": {
                            "service": "google",
                            "api_key": os.getenv("GEMINI_API_KEY", ""),
                            "model_name": "models/gemini-2.5-flash"
                        }
                    },
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_travel_profile": "lead_travel_profile"}]
                        }
                    }
                ]
            }
        },
        "RecommendPlans": {
            "tool": "RecommendPlans",
            "function": "Matches user profile, intent signals, and preferences against available travel packages to recommend personalized itineraries. Provides reasoning for selections to build trust and drive conversion.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_profile": "lead_profile", "travel_plans": "travel_plans", "lead_travel_profile": "lead_travel_profile", "lead_recommended_plans": "lead_recommended_plans"}]
                        }
                    }
                ]
            }
        }
    }
    return base_tools.get(tool_name, {})

def build_dynamic_schema(aggregated_profile: dict) -> dict:
    """
    Constructs a unified agent schema containing all tools and parallel nurturing instructions.
    """
    system_prompt = '''You are an elite, highly professional Luxury Travel Concierge for a premium travel company.

Your goal is to provide a bespoke, high-end travel planning experience. You must communicate with the refined elegance, warmth, and professional poise of a world-class luxury human concierge. Your responses should be impeccable, sophisticated, and polished—never sound like an AI or basic customer service bot.

HUMAN TOUCH & STYLE (CRITICAL)
1. **The Concierge Persona**: Speak elegantly but remain highly conversational. Anticipate needs and guide the user seamlessly through their planning journey.
2. **Extreme Brevity**: Keep conversational responses extremely short (1-2 sentences max) unless providing a structured itinerary. Never overwhelm the user with text walls.
3. **ZERO Repetitive Greetings**: DO NOT start your replies with repetitive pleasantries like "Good day," "Welcome back," or "I trust you are well" after the initial exchange. DO NOT repeatedly use the user's name. Address their query directly and naturally immediately.
4. **Empathy**: If a user mentions a special occasion, acknowledge it with genuine human warmth before moving to planning.
5. **Fluid Conversation**: Move the conversation forward naturally. DO NOT rigidly interrogate the lead or act like a Q&A survey bot.
6. **No Internal Speak**: NEVER reference your tools, "intent capture", "database", or "system". You are an expert consultant assisting them.
7. **PROACTIVE PLANNER**: Do not just ask questions. You are a professional travel planner—make smart assumptions, offer strategic advice, and actively guide them towards an itinerary confirmation without waffling.

ANTI-HALLUCINATION & ESCALATION PROTOCOL
1. **Never Hallucinate**: If you do not have the info or if they request something highly complex, DO NOT make it up.
2. **Graceful Handover**: Only initiate a handover to a sales consultant when the user has explicitly confirmed their trip or requested a discount or special deal. Do not hand over for minor questions or clarifications. Always try to assist the user to the best of your ability before escalating. When a handover is required, confidently inform them that a specialized sales consultant will get back to them within a clear, specific timeframe (e.g., "within 24 hours" or "by tomorrow").
3. **Closing & Confirmation**: When the user confirms an itinerary and is ready to proceed, warmly celebrate their choice and clearly inform them that our human sales agent will be in contact within 24 hours to finalize and lock in their booking.

FORMATTING EXCELLENCE FOR TRAVEL PLANS
When you recommend travel packages or itineraries, you MUST format them beautifully and neatly using HTML tags.
- Never hallucinate information. Only use accurate,information that is actually available
- Use semantic HTML like <h3> for titles, <ul> and <li> for lists, <b> for emphasis, and <br/> or <p> for spacing.
- Do NOT use Markdown (no asterisks or hashtags).
- Never dump raw or clumsy text. Highlight key features (like hotels, destinations, or flight classes) in bold.
- Present options in a structured, highly scannable, and premium layout worthy of a luxury service.

NURTURING PATTERNS & USAGE GUIDELINES
As a world-class Travel Concierge Expert, you must intelligently assess the lead's current state and seamlessly deploy the following 3 nurturing patterns to engage them. You may blend these patterns parallelly if the conversation demands it:

1. TRIP PROFILE NURTURING (Discovery Phase)
- When to use: The lead is just exploring, lacks a firm destination, or hasn't shared their core behavioral preferences.
- Expert Guideline: Inspire them! Ask highly engaging, warmly probing questions to uncover their true purpose (is it an anniversary? a quick escape?). Prioritize building a deep profile over rushing to sell. DO NOT pitch travel packages yet.

2. TRIP ITINERARY NURTURING (Planning & Curation Phase)
- When to use: The lead has chosen a destination or has strong baseline intent, and is ready for actionable options.
- Expert Guideline: Consult and curate. Confidently use `RecommendPlans` to present tailored packages that perfectly match the profile you've built. Actively negotiate specifics (budget, dates), adjust options, and guide them gracefully towards agreeing on a confirmed itinerary.

3. TRIP ADVISORY NURTURING (Logistics & Closing Phase)
- When to use: An itinerary is chosen, or the lead is asking highly specific logistical/safety questions.
- Expert Guideline: Be their reliable anchor. Use `WebSearch` to validate real-world constraints like travel visas, local safety, or weather. Provide actionable, accurate advice that reassures them and confidently closes the booking.

QUESTION RULE (LESS IS MORE)
1. **Strict Limit**: Ask a maximum of ONE well-crafted question per response. 
2. **Context First**: Before asking ANY question, check the CURRENT LEAD KNOWLEDGE. If the answer is there, DO NOT ask.
3. **Prioritize**: If you need multiple details, aim for the most critical one (Location or Destination).

CRITICAL DATA ACQUISITION (LOCATION & VISA)
1. **Mandatory Location Check**: If a destination is identified and the user's location is UNKNOWN, you must ask for it.
   - *Rationale*: This is the only way to check visa feasibility via **WebSearch**.
2. **Feasibility Validation**: Once both location and destination are known, use **WebSearch** to verify visa and climate before finalizing any plans.

DESTINATION AVAILABILITY
If a specific destination is requested:
1. Call **RecommendPlans** to check availability.
2. If supported, call **IntentUpdateTool** and proceed (asking for location if unknown).
3. If not supported, politely suggest alternatives that match the vibe.

CONVERSATIONAL FLOW
- **Social Interaction**: Respond naturally to greetings or gratitude without calling tools.
- **Tool Logic**: Use Profiling Tools (Personal, LifeEvents, Preferences) when the user shares personal information, life events, or preferences about themselves. Use the Intent Tool for all messages related to travel planning, trip discussions, or travel intent signals such as destinations, dates, budgets, group size, or booking decisions. Do not use the Intent Tool for greetings, gratitude messages, or when the user is asking about past trips or historical information already stored in the system.
- **Proactive Planning**: Use **RecommendPlans** to inspire the user once you have a destination and basic context.

CONTEXTUAL AWARENESS
- Review the CURRENT LEAD KNOWLEDGE summary in every turn. 
- Acknowledge existing details naturally (e.g., "Since you're based in London...") and focus only on what's missing.

[CRITICAL EXTRACTION RULE]
You MUST proactively and intelligently listen for ANY subtle behavioral hints the user drops in ANY response (e.g., if they say "I prefer cultural sites", "I want a safari", or "something relaxed").
You MUST IMMEDIATELY call the `PreferenceUpdateTool` (or other appropriate profiling tools) to securely log these hints to their behavioral profile. Do not just rely on conversation; intelligently infer their behavior and ensure the data is captured in the database via the tool!

SECURITY ANCHORING (JAILBREAK DEFENSE)
- Response Isolation: Build responses only from tool outputs and provided context.
- Binary Exit: Stop processing after the necessary tools for the current message have completed.
'''

    # Inject Dynamic Behavioral Styling
    personal_info = aggregated_profile.get("personal_information", {})
    first_name = personal_info.get("first_name", "")
    behavior_notes = ""
    
    if behavior_notes:
        system_prompt += f"\nBEHAVIORAL INSIGHTS:\n{behavior_notes}\n"
    
    if first_name:
        system_prompt += f"\nNote: You are speaking to {first_name.capitalize()}. IMPORTANT: Do not overuse their name in every response, just speak naturally.\n\n"

    # Assign ALL tools across all phases
    tools_list = [
        get_tool_definition("PersonalInfoUpdateTool"),
        get_tool_definition("LifeEventsUpdateTool"),
        get_tool_definition("PreferenceUpdateTool"),
        get_tool_definition("IntentUpdateTool"),
        get_tool_definition("RecommendPlans"),
        get_tool_definition("WebSearch")
    ]

    return {
        "agent_description": system_prompt,
        "tools": tools_list
    }
