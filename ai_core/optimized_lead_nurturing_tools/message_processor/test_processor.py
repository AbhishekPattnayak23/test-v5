import asyncio
import json
import logging
import os
from datetime import datetime, timezone

from ai_core.optimized_lead_nurturing_tools.message_processor.personal_info import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.behavior_info import BehaviorInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.trip_intent_info import TripIntentUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.question_signals import QuestionSignalExtractor
from ai_core.optimized_lead_nurturing_tools.message_processor.message_processor import MessageProcessor

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("TestProcessor_Optimised")

async def run_test(test_email, test_session_id, test_query):
    logger.info("Initializing Optimized Tools...")
    try:
        personal_tool = PersonalInfoUpdateTool()
        behavior_tool = BehaviorInfoUpdateTool()
        trip_intent_tool = TripIntentUpdateTool()
        question_tool = QuestionSignalExtractor()
        
        processor = MessageProcessor(
            personal_tool=personal_tool,
            behavior_tool=behavior_tool,
            trip_intent_tool=trip_intent_tool,
            question_tool=question_tool
        )

        logger.info(f"Starting processing for query: '{test_query}'")
        start_time = datetime.now()
        
        results = await processor.process_message(
            email=test_email,
            query=test_query,
            session_id=test_session_id
        )
        
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        logger.info(f"Processing completed in {duration:.2f} seconds.")
        print("\n" + "="*50)
        print(" MESSAGE PROCESSOR TEST RESULTS")
        print("="*50)
        print(json.dumps(results, indent=2, default=str))
        print("="*50 + "\n")

    except Exception as e:
        logger.error(f"Test failed: {e}")

if __name__ == "__main__":
    # test_email = "test_lead_1@example.com"
    # test_session_id = "session_1"
    # test_query = (
    #     "i am planning for this trip in the month of june"
    # )
    # asyncio.run(run_test(test_email, test_session_id, test_query))

    test_email = "deekshitha.pp@gmail.com"
    test_session_id = "session_56789"

    test_queries = [
        "Hi, I'm Sam from New York. I'm looking for a 10-day luxury trip to Japan in June. Can you suggest some 5-star hotels in Tokyo?",
        "Actually, I've decided to bring my kids along, so I'll need a family suite instead of a single room.",
        # "Can you also check if there are any Disney Sea tickets available for those dates in Tokyo?",
        "We are also thinking of extending the visit to 14 days and including a few nights in Kyoto. Is the Shinkansen easy to use with kids?",
        # "I'd love to stay in a traditional Ryokan in Kyoto, but it must have private vegetarian meal options.",
        "My budget for this whole family trip is around $25,000. Does that sound realistic for a luxury experience?"
    ]

    async def run_suite():
        for i, query in enumerate(test_queries, 1):
            print(f"\n{'='*30} Test Case {i} {'='*30}")
            print(f"Query: {query}")
            await run_test(test_email, test_session_id, query)
            print(f"{'='*70}\n")

    asyncio.run(run_suite())

# command to run
# python -m ai_core.optimized_lead_nurturing_tools.message_processor.test_processor