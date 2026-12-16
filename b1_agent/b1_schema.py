enterprise_knowledge = {
    "tool": "B1_Nourish_Phase_Classifier",
    "name": "Nourish Planning Agent",
    "function": "Determines Phase and Nurturing State by auditing trip intent metadata.",
    "enterprise_knowledge": {
        "enterprise_inference_knowledge": {
            "mandatory_fields": [
                "Destination",
                "Duration",
                "Budget"
            ],
            "guiding_fields": [
                "Reason for travel",
                "Activities",
                "Theme",
                "Group Size",
                "Start location",
                "Start Date",
                "End Date"
            ],
            "thresholds": {
                "max_matching_products": 5,
                "book_score": 95,
                "ask_threshold": 2
            }
        },
        "enterprise_integration_knowledge": [
            {
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "collections": [
                        {
                            "trip_intent": "lead_trip_intents"
                        }
                    ]
                }
            }
        ]
    }
}