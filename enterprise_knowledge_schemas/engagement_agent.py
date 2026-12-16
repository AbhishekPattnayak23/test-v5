import os

# ENGAGEMENT AGENT SCHEMA (Separate Agent Flow)
ENGAGEMENT_AGENT_SCHEMA = {
    "agent_description": "Specialized agent for analyzing lead engagement and recommending follow-up actions.",
    "tools": [
        {
            "tool": "EngagementAnalyserTool",
            "function": "Analyzes lead engagement patterns and interaction history to assess engagement level, identify dropouts, and recommend re-engagement strategies. Determines optimal timing and channel for follow-up actions.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [
                                {"lead_interactions": "lead_interactions"},
                                {"lead_profile": "lead_profile"},
                                {"lead_travel_profile": "lead_travel_profile"}
                            ]
                        }
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "Default configuration for engagement analysis.",
                        "inference_values": {
                            "reengage_after_days": 2,
                            "max_attempts": 3,
                            "dropout_after_days": 2 #chaged to 2 days for testing
                        }
                    }
                ]
                
            }
        }
    ]
}
