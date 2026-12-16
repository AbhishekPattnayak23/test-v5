import os

# DATA INGESTION SCHEMA
TRAVEL_PRODUCTS_INGESTION_SCHEMA = {
    "agent_description": "Handles the ingestion and classification of travel plans into the database.",
    "tools": [
        {
            "tool": "TravelProductClassifier",
            "function": "Classifies travel products into specific intent categories based on text analysis of titles and itineraries.",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"updated_travel_plans": "updated_travel_plans"}]
                        }
                    }
                ],
                "enterprise_inference_knowledge": [
                    {
                        "inference_description": "classes for travel intents",
                        "inference_context": {
                            "context": "whenever classifying travel products, use these keyword-based definitions to determine the reasons."
                        },
                        "inference_values": {
                            "categorical": {
                                "culture": ["temple", "shrine", "tradition", "culture", "local experience", "heritage walk"],
                                "heritage": ["historic", "heritage", "unesco", "ancient"],
                                "religious_spiritual": ["pilgrimage", "spiritual", "sacred", "prayer", "ritual", "darshan"],
                                "historical_learning": ["museum", "history", "memorial", "war", "exhibition"],
                                "leisure_relaxation": ["free time", "leisure", "relax", "slow pace", "resort", "beach", "spa"],
                                "family_trip": ["family", "kids", "fun", "child-friendly"],
                                "romantic_trip": ["honeymoon", "romantic", "couple", "private", "candlelight dinner", "sunset cruise"],
                                "group_travel": ["group tour", "fixed departure", "tour manager"],
                                "solo_travel": ["solo", "independent", "self-guided", "backpacking", "self exploration"],
                                "first_time_abroad": ["visa included", "all inclusive", "guided tour", "multi-city"],
                                "luxury_experience": ["luxury", "premium", "5 star", "exclusive", "private transfer", "fine dining"],
                                "budget_travel": ["budget", "affordable", "economy", "low cost", "group savings", "shared transport"],
                                "adventure": ["adventure", "trek", "hiking", "rafting", "ski", "trekking", "water sports", "skiing"],
                                "nature_scenic": ["scenic", "nature", "landscape", "view", "garden", "forest", "mountain"],
                                "wildlife": ["wildlife", "animals", "safari", "safari", "animal interaction", "national park", "zoo", "sanctuary"],
                                "food_exploration": ["food", "cuisine", "street food", "dining", "food market", "restaurant area", "food tour", "local dining"],
                                "shopping": ["shopping", "market", "mall", "bazaar", "free time shopping", "shopping street", "mall"],
                                "nightlife": ["nightlife", "club", "bar", "pub", "bar area", "party", "night tour"],
                                "photography": ["photo stop", "viewpoint", "iconic", "scenic", "landmark"],
                                "theme_park_fun": ["theme park", "rides", "amusement", "rides", "shows", "theme park"],
                                "educational_trip": ["learning", "educational", "study", "museum", "science center", "guided learning"],
                                "bucket_list": ["iconic", "must visit", "famous", "world landmark", "landmark visit"],
                                "festival_event": ["festival", "event", "celebration", "event ground"],
                                "wellness": ["wellness", "spa", "yoga", "retreat", "massage", "meditation", "wellness resort"]
                            }
                        }
                    }
                ]
            }
        }
    ]
}
