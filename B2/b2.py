import time
from typing import Dict, List

from B2.hitl import HITLEngine
from B2.focus_selector import FocusSelector
from B2.content_generator import ContentGenerator


class B2Agent:

    """
    B2 Agent

    Purpose:
    End-to-end conversational orchestration layer.

    Flow:
    1. HITL Evaluation
    2. Focus Determination
    3. Content Generation

    Final Output:
    - HITL object
    OR
    - Generated conversational message with updated metrics
    """

    def __init__(
        self,
        llm,
        config: Dict,
        thresholds: Dict
    ):

        # -------------------------------------------------
        # CONFIG
        # -------------------------------------------------

        self.config = config

        self.thresholds = thresholds

        # -------------------------------------------------
        # HITL ENGINE
        # -------------------------------------------------

        self.hitl_engine = HITLEngine(
            config={
                "core_dimensions": config.get(
                    "core_dimensions",
                    [
                        "destination",
                        "budget",
                        "dates"
                    ]
                ),

                "progress_threshold": config.get(
                    "progress_threshold",
                    4
                )
            }
        )

        # -------------------------------------------------
        # FOCUS SELECTOR
        # -------------------------------------------------

        self.focus_selector = FocusSelector(
            priority_order=config[
                "priority_order"
            ],
            thresholds=thresholds
        )

        # -------------------------------------------------
        # CONTENT GENERATOR
        # -------------------------------------------------

        self.content_generator = ContentGenerator(
            llm=llm,

            prompt_templates=config[
                "prompt_templates"
            ],

            channel_map=config.get(
                "channel_map",
                {}
            )
        )

    # =====================================================
    # MAIN ENTRY
    # =====================================================

    def run(
        self,
        runtime: Dict
    ) -> Dict:
        start_time = time.perf_counter()

        # -------------------------------------------------
        # STEP 1: HITL EVALUATION
        # -------------------------------------------------

        hitl_result = self.hitl_engine.evaluate(
            runtime
        )

        if hitl_result:

            return {
                "type": "HITL",

                "data": hitl_result
            }

        # -------------------------------------------------
        # STEP 2: FOCUS SELECTION
        # -------------------------------------------------

        focus_directive = (
            self.focus_selector.determine(
                runtime
            )
        )

        # -------------------------------------------------
        # STEP 3: CONTENT GENERATION
        # -------------------------------------------------

        message = (
            self.content_generator.generate(
                focus_directive,
                runtime
            )
        )

        # -------------------------------------------------
        # STEP 4: STATE UPDATE (Progress Tracking)
        # -------------------------------------------------
        
        progress_made = self._detect_progress(runtime, focus_directive)
        
        current_turns = runtime.get("conversation", {}).get("turns_since_progress", 0)
        updated_turns = 0 if progress_made else current_turns + 1

        # -------------------------------------------------
        # STEP 5: ASK DETECTION (Deterministic)
        # -------------------------------------------------

        asked_dimensions = self._get_asked_dimensions(focus_directive)

        end_time = time.perf_counter()
        time_taken_ms = round((end_time - start_time) * 1000, 2)

        # -------------------------------------------------
        # FINAL OUTPUT
        # -------------------------------------------------

        return {

            "type": "MESSAGE",

            "data": {

                "focus_directive":
                    focus_directive,

                "message":
                    message,

                "asked_dimensions":
                    asked_dimensions,
                
                "updated_metrics": {
                    "turns_since_progress": updated_turns,
                    "execution_time_ms": time_taken_ms
                }
            }
        }

    def _get_asked_dimensions(self, focus: Dict) -> List[str]:
        """
        Deterministically identifies the TI parameters targeted in the current turn.
        Relying on the orchestration focus directive rather than keyword analysis.
        """
        # Define tones that explicitly target a dimension for elicitation
        elicitation_tones = [
            "direct_elicitation",
            "indirect_elicitation",
            "guided_narrowing",
            "bridge",
            "drive"
        ]

        detected = []
        target = focus.get("target_dimension")

        if focus.get("focus_tone") in elicitation_tones and target:
            detected.append(target)

        return detected



    def _detect_progress(self, state: Dict, focus: Dict) -> bool:
        """
        Detects if the current turn resulted in forward movement.
        """
        # Presentation of results is always progress
        if focus.get("focus_tone") == "present":
            return True
            
        # If we are in PLAN phase and not bridging, we count it as progress
        if state["phase"] == "PLAN" and focus.get("focus_tone") != "bridge":
            return True
            
        return False


# =====================================================
# INLINE FOCUS-TYPE DEBUG
# =====================================================
# if __name__ == "__main__":
#     class SimpleLLM:
#         def invoke(self, prompt: str):
#             return "[LLM response placeholder]"

#     config = {
#         "core_dimensions": ["destination", "budget", "dates"],
#         "progress_threshold": 4,
#         "priority_order": ["destination", "budget", "dates", "group_size", "reason", "activities", "start_location"],
#         "channel_map": {
#             "whatsapp": "short conversational",
#             "email": "structured detailed"
#         },
#         "prompt_templates": {
#             "direct_elicitation": {"job": "Ask clearly about {dimension}", "example": "Could you share your budget range?"},
#             "indirect_elicitation": {"job": "Explore preferences around {dimension}", "example": "What kind of destinations excite you?"},
#             "guided_narrowing": {"job": "Help user narrow options for {dimension}", "example": "Would you prefer luxury or adventure?"},
#             "present": {"job": "Present recommendations clearly", "example": "Here are a few options you may like..."},
#             "bridge": {"job": "Handle recommendation or feasibility issue", "example": "We may need to adjust a few preferences..."},
#             "drive": {"job": "Push decision toward convergence", "example": "Which option feels closest to your ideal trip?"},
#             "respond": {"job": "Respond to user query naturally", "example": "Absolutely — here's what I suggest..."}
#         }
#     }

#     thresholds = {
#         "destination": 2,
#         "budget": 2,
#         "dates": 2,
#         "group_size": 2,
#         "reason": 2,
#         "activities": 2,
#         "start_location": 2
#     }

#     focus_debug_scenarios = [
#         {
#             "id": "missing_phase_nurturing",
#             "description": "Missing phase and nurturing_state should fall back to respond.",
#             "expectation": "respond",
#             "runtime": {
#                 "user_query": "do you have any plans for maldives",
#                 "phase": None,
#                 "nurturing_state": None,
#                 "ti_parameters": {
#                     "destination": {"state": "Known", "value": "Maldives"},
#                     "budget": {"state": "Unknown", "value": None},
#                     "dates": {"state": "Unknown", "value": None}
#                 },
#                 "recommendation": {"has_results": True},
#                 "conversation": {
#                     "is_first_turn_in_phase": True,
#                     "turns_since_progress": 0,
#                     "last_user_message": "do you have any plans for maldives"
#                 },
#                 "feasibility": {"status": "CLEAR"},
#                 "intent": {"velocity": "STABLE"},
#                 "channel": "chat"
#             }
#         },
#         {
#             "id": "discover_inspire_unresolved",
#             "description": "DISCOVER + INSPIRE with unresolved TI should produce indirect_elicitation.",
#             "expectation": "indirect_elicitation",
#             "runtime": {
#                 "user_query": "do you have any plans for maldives",
#                 "phase": "DISCOVER",
#                 "nurturing_state": "INSPIRE",
#                 "ti_parameters": {
#                     "destination": {"state": "Known", "value": "Maldives"},
#                     "budget": {"state": "Unknown", "value": None},
#                     "dates": {"state": "Unknown", "value": None}
#                 },
#                 "recommendation": {"has_results": True},
#                 "conversation": {
#                     "is_first_turn_in_phase": True,
#                     "turns_since_progress": 0,
#                     "last_user_message": "do you have any plans for maldives"
#                 },
#                 "feasibility": {"status": "CLEAR"},
#                 "intent": {"velocity": "STABLE"},
#                 "channel": "chat"
#             }
#         },
#         {
#             "id": "actual_b2_runtime_debug",
#             "description": "Exact runtime payload from b2_runtime_debug.json for focus-type debugging.",
#             "expectation": "indirect_elicitation",
#             "runtime": {
#                 "user_query": "do you have any plans for maldives",
#                 "phase": "DISCOVER",
#                 "nurturing_state": "INSPIRE",
#                 "ti_parameters": {
#                     "destination": {
#                         "state": "Known",
#                         "value": "(Maldives, country)",
#                         "confidence": "high",
#                         "asked_count": 0
#                     },
#                     "start_date": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "end_date": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "duration": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "group_size": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "budget": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "reason_for_travel": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "activities": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "theme": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "start_location": {
#                         "state": "Unknown",
#                         "value": None,
#                         "confidence": None,
#                         "asked_count": 0,
#                         "exclusions": None
#                     },
#                     "is_booking_confirmed": None,
#                     "current_turn": 1,
#                     "last_progress_turn": 1,
#                     "turns_since_progress": 0,
#                     "lead_id": "mangapathi5@gmail.com",
#                     "trip_id": "trip_43f62635",
#                     "last_updated": "2026-05-15T12:12:14.615421+00:00",
#                     "created_at": "2026-05-15T12:12:14.615421+00:00"
#                 },
#                 "recommendation": {"has_results": True},
#                 "recommended_plans": [
#                     {
#                         "tool_worked": True,
#                         "message": "1 plans recommended",
#                         "tool_output": [
#                             {
#                                 "item_id": "69fd82b0f5a99ed4d9e216ec",
#                                 "match_score": 35.0,
#                                 "item_data": {
#                                     "product_name": "Maldives Honeymoon Special – Meeru Maldives Resort Island",
#                                     "product_type": "FIT Package",
#                                     "product_ratings": "4.5",
#                                     "static_core": {
#                                         "duration": {"nights": 3, "days": 4},
#                                         "country": "Maldives",
#                                         "base_route": ["Male", "Meeru Island Resort"],
#                                         "cities_covered": ["Male", "Meeru Island"],
#                                         "transport_included": {
#                                             "flight": "Not included (optional add-on available)",
#                                             "flight_class": "Economy (upgrade available)",
#                                             "local_transfer": "Return Seaplane Transfer",
#                                             "rail": "Not applicable"
#                                         },
#                                         "hotel_plan": {
#                                             "category": "4 Star / 5 Star Resort Experience",
#                                             "nights_distribution": [
#                                                 {"city": "Meeru Maldives Resort Island", "nights": 3}
#                                             ]
#                                         },
#                                         "meals": {
#                                             "breakfast": "Daily breakfast (part of Full Board plan)",
#                                             "lunch": "Included (Full Board)",
#                                             "dinner": "Included (Full Board)"
#                                         }
#                                     },
#                                     "package_price": {
#                                         "price_per_person": 113049,
#                                         "discounted_price_per_person": 102923,
#                                         "negotiable": True
#                                     },
#                                     "itinerary": [
#                                         {"day": 1, "title": "Arrival in Maldives", "destination": "Male / Meeru Island", "description": "Arrival at Male airport and transfer by seaplane to Meeru Maldives Resort Island. Check-in and leisure time."},
#                                         {"day": 2, "title": "Leisure Day at Resort", "destination": "Meeru Island", "description": "Enjoy full board meals and explore resort activities, beaches, and in-house facilities."},
#                                         {"day": 3, "title": "Leisure Day at Resort", "destination": "Meeru Island", "description": "Relax with spa discounts, beach activities, floating breakfast experience and resort amenities."},
#                                         {"day": 4, "title": "Departure", "destination": "Male", "description": "Breakfast at resort, check-out and return seaplane transfer to Male Airport."}
#                                     ],
#                                     "inclusions": [
#                                         "03 nights stay at Meeru Maldives Resort Island (Beach Pool Villa)",
#                                         "Full Board meals",
#                                         "Return seaplane transfers",
#                                         "Green tax",
#                                         "Complimentary floating breakfast",
#                                         "Complimentary fruit plate, flowers & sparkling wine (honeymoon)",
#                                         "Free bicycle usage",
#                                         "Daily boat trip to house reef",
#                                         "Spa discount (20% early bird offer)",
#                                         "Welcome chef amenities"
#                                     ],
#                                     "exclusions": [
#                                         "International airfare",
#                                         "Travel insurance (if not selected)",
#                                         "Personal expenses",
#                                         "Optional activities",
#                                         "Early check-in / late check-out",
#                                         "TCS & GST"
#                                     ],
#                                     "customization": {
#                                         "departure_city": "Flexible from major Indian cities",
#                                         "travel_dates": "On request (subject to availability)",
#                                         "meal_preference": ["Vegetarian", "Jain meals on request", "Non-Vegetarian"],
#                                         "room_type": ["Beach Villa", "Beach Pool Villa (included)", "Water Villa upgrade available"],
#                                         "hotel_upgrade": ["Water Villa upgrade", "Overwater Suite upgrade"],
#                                         "flight_upgrade": ["Premium Economy", "Business Class"],
#                                         "sightseeing_addons": ["Sunset Cruise", "Dolphin Cruise", "Snorkeling Trip", "Private Sandbank Picnic"],
#                                         "free_day_modification": ["Private candlelight dinner on beach", "Floating breakfast upgrade", "Spa package inclusion"],
#                                         "insurance_addon": True,
#                                         "special_assistance": ["Honeymoon decoration setup", "Anniversary celebration", "Special dietary meals"]
#                                     },
#                                     "negotiation": {
#                                         "package_price": {"listed_price_per_person": 113049, "negotiable": True},
#                                         "discounts": ["Honeymoon discount", "Early booking offer", "Seasonal deal"],
#                                         "active_offer": {"title": "Limited Time Deal", "value": 10126, "currency": "INR"},
#                                         "freebies_possible": ["Free floating breakfast", "Complimentary honeymoon decor", "Free spa discount upgrade"],
#                                         "payment_terms": ["Booking amount required", "Balance before departure", "EMI options available"],
#                                         "visa_fee_adjustment": "Visa on arrival included",
#                                         "cancellation_terms": "Hotel policy applicable (varies by season)"
#                                     },
#                                     "product_title": "Meeru Maldives Honeymoon Escape: 4D/3N Beach Pool Villa with Full Board + Seaplane",
#                                     "product_title_description": "Celebrate your honeymoon at Meeru Maldives Resort Island with a 4 days/3 nights stay in a Beach Pool Villa, full-board meals, and return seaplane transfers from Malé. Enjoy romantic touches like a complimentary floating breakfast plus honeymoon amenities (fruit, flowers & sparkling wine), free bicycles, daily house-reef boat trips, and an early-bird spa discount—with optional upgrades to Water Villas, flights, and cruises.",
#                                     "_id": "69fd82b0f5a99ed4d9e216ec",
#                                     "score_breakdown": {
#                                         "destination": {"raw_score": 100.0, "weight": 0.35, "weighted_score": 35.0},
#                                         "budget": {"raw_score": 0.0, "weight": 0.2, "weighted_score": 0.0},
#                                         "behavior": {"raw_score": 0.0, "weight": 0.15, "weighted_score": 0.0}
#                                     }
#                                 },
#                                 "feasibility": "Travel to the Maldives in 2026 is generally feasible, with most nationalities receiving a free 30-day visa on arrival. The safety risk is moderate due to a low crime rate, particularly on resort islands, but with an elevated threat of terrorism and potential civil unrest in non-resort areas like Malé, alongside strict local laws and potential water hazards. Weather varies between a dry season (Dec-Apr) and a wet season (May-Nov) with brief, intense showers.",
#                                 "risk_level": "moderate"
#                             }
#                         ],
#                         "time_stamp": "2026-05-15 12:12:26.480989+00:00",
#                         "tool_fail_reason": None
#                     }
#                 ],
#                 "intent": {"velocity": "STABLE"},
#                 "conversation": {
#                     "is_first_turn_in_phase": True,
#                     "turns_since_progress": 0,
#                     "last_message_type": None,
#                     "last_message_dimension": None,
#                     "last_user_message": "do you have any plans for maldives",
#                     "last_asked_dimension": None
#                 },
#                 "feasibility": {"status": "ISSUE"},
#                 "channel": "chat"
#             }
#         }
#     ]

#     agent = B2Agent(llm=SimpleLLM(), config=config, thresholds=thresholds)
#     print("\n" + "="*60)
#     print("B2 FOCUS-TYPE DEBUG")
#     print("="*60 + "\n")

#     for scenario in focus_debug_scenarios:
#         print(f"ID: {scenario['id']}")
#         print(f"DESCRIPTION: {scenario['description']}")
#         directive = agent.focus_selector.determine(scenario["runtime"])
#         focus_tone = directive.get("focus_tone")
#         target_dimension = directive.get("target_dimension")
#         print(f"EXPECTED: {scenario['expectation']}")
#         print(f"ACTUAL:   {focus_tone}")
#         print(f"TARGET:   {target_dimension}")
#         print(f"QUERY:    {directive.get('user_query')}")
#         print("PASS" if focus_tone == scenario["expectation"] else "FAIL")
#         print("" + "-"*60 + "\n")

#     agent = B2Agent(llm=SimpleLLM(), config=config, thresholds=thresholds)
#     print("\n" + "="*60)
#     print("B2 FOCUS-TYPE DEBUG")
#     print("="*60 + "\n")

#     for scenario in focus_debug_scenarios:
#         print(f"ID: {scenario['id']}")
#         print(f"DESCRIPTION: {scenario['description']}")
#         directive = agent.focus_selector.determine(scenario["runtime"])
#         focus_tone = directive.get("focus_tone")
#         target_dimension = directive.get("target_dimension")
#         print(f"EXPECTED: {scenario['expectation']}")
#         print(f"ACTUAL:   {focus_tone}")
#         print(f"TARGET:   {target_dimension}")
#         print(f"QUERY:    {directive.get('user_query')}")
#         print("PASS" if focus_tone == scenario["expectation"] else "FAIL")
#         print("" + "-"*60 + "\n")

