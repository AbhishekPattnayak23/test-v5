from langgraph.prebuilt import create_react_agent
from langchain_core.messages import HumanMessage
from typing import List, Any

#lead nurturing tools 

from ai_core.optimized_lead_nurturing_tools.websearch_tool import GoogleWebSearch
from ai_core.optimized_lead_nurturing_tools.product_matching_agent.product_matching import ProductMatcher
from ai_core.optimized_lead_nurturing_tools.profiling_agent.life_events_update_tool import LifeEventsUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.preference_update_tool import PreferenceUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.personal_info_update_tool import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.behavior_signal_update_tool import BehaviorSignalUpdateTool
from ai_core.optimized_lead_nurturing_tools.intent_agent.intent_update_tool import IntentUpdateTool
from ai_core.optimized_lead_nurturing_tools.action_agent.email_reply_tool import EmailReplyTool
from ai_core.optimized_lead_nurturing_tools.action_agent.whatsapp_reply_tool import WhatsAppReplyTool
from ai_core.optimized_lead_nurturing_tools.engagement_agent.engagement_analyser_tool import EngagementAnalyserTool
import json
import logging
from datetime import datetime
from utils.timer import timeit

#logger
logger = logging.getLogger(__name__)



# tools objects
lead_nurturing_tools={
    # "EventSummarizer": EventSummarizer,
    # "IntentAnalyzer": IntentAnalyzer,
    # "JourneyOrchestrator": JourneyOrchestrator,
    # "RecommendPlans": RecommendPlans,
    # "LeadProfiling": LeadProfiling,
    # "ActionExecution": ActionExecution,
    # "DropoutClassifier": DropoutClassifier,
    # "ContentCreator": ContentCreator,
    # "LeadProfiling":ProfilingTool,
    "RecommendPlans": ProductMatcher,
    "WebSearch": GoogleWebSearch,
    "LifeEventsUpdateTool": LifeEventsUpdateTool,
    "PreferenceUpdateTool": PreferenceUpdateTool,
    "PersonalInfoUpdateTool": PersonalInfoUpdateTool,
    "IntentUpdateTool": IntentUpdateTool,
    "BehavioralSignalUpdateTool": BehaviorSignalUpdateTool,
    "EmailReplyTool": EmailReplyTool,
    "WhatsAppReplyTool": WhatsAppReplyTool,
    "EngagementAnalyserTool": EngagementAnalyserTool
}


class Agent:
    def __init__(self, llm: Any, agent_schema: dict, instructor_client: Any):
        """
        Initialize the Agent using LangGraph's prebuilt React agent.
        
        Args:
            llm: The language model to use (must bind_tools compatible).
            agent_schema: Dictionary defining the agent's content, tools, and description.
        """
        self.llm = llm
        self.llm_client = instructor_client
        
        # Extract details from schema
        agent_description = agent_schema.get("agent_description", "")
        tools_definitions = agent_schema.get("tools", [])
        logger.info("Initialized Agent Details")
        # Initialize tools based on schema
        # We use lead_nurturing_tools map to find the classes
        # self.tools = []
        self.tools = []
        self.tool_instances = [] 

        for tool_def in tools_definitions:
            tool_class_name = tool_def.get("tool")
            tool_config = tool_def.get("enterprise_knowledge") or tool_def.get("config", {})
            
            tool_class = lead_nurturing_tools.get(tool_class_name)
            if tool_class:
                # Instantiate the tool class, passing 'self' (the agent) and the config
                # The tool class expects (agent_object, config)
                tool_instance = tool_class(agent_object=self, ep_knowledge=tool_config)
                self.tool_instances.append(tool_instance)
                if hasattr(tool_instance, 'tool'):
                    # Wrap the tool function with logging
                    original_tool = tool_instance.tool
                    
                    def create_wrapped_func(tool_obj):
                        orig_func = tool_obj.func
                        tool_name = tool_obj.name
                        
                        def wrapped_func(*args, **kwargs):
                            logger.info(f"\n[Tool Call: {tool_name}]\nInputs: {json.dumps(kwargs, indent=2, default=str) if kwargs else args}")
                            return orig_func(*args, **kwargs)
                        return wrapped_func

                    original_tool.func = create_wrapped_func(original_tool)
                    self.tools.append(original_tool)


        # Construct system prompt
        final_system_prompt = f"{agent_description}\n\nNOTE: The output of the agent is the output of the last tool."
        
        # Initialize the graph
        # create_react_agent automatically handles tool calling and execution loop
        self.graph = create_react_agent(model=llm, tools=self.tools, prompt=final_system_prompt)

    @timeit(step_name="Agent Run", timing_type="Run")
    def run(self, input: str, config: dict = None) -> str:
        """
        Invoke the agent and return only the final string response.
        """
        result = self.run_detailed(input, config)
        if "error" in result:
            return result["error"]
        
        # If it's the structured result from run_detailed
        if "messages" in result:
            return result['messages'][-1].content
        
        # If it's a direct tool output from fast path
        return str(result)


    def run_detailed(self, input: str, config: dict = None) -> dict:
        """
        Invoke the agent and return the full execution results, including tool outputs.
        """
        from utils.security_patterns import filter_jailbreak_inputs
        input = filter_jailbreak_inputs(input)
        
        try:
            # Try to parse if input is a JSON string of parameters
            input_data = json.loads(input)
        except (ValueError, TypeError):
            input_data = input

        # ✅ SINGLE TOOL FAST PATH
        if len(self.tool_instances) == 1:
            tool_instance = self.tool_instances[0]
            try:
                logger.info(f"\n[Single Tool Fast Path: {tool_instance.name}]\nInputs: {json.dumps(input_data, indent=2) if isinstance(input_data, dict) else input_data}")
                if isinstance(input_data, dict):
                    output = tool_instance.run(**input_data)
                else:
                    output = tool_instance.run(input_data)
                
                # Return in a format similar to graph result for consistency
                return {
                    "tool_results": [{
                        "tool": tool_instance.name,
                        "output": output
                    }],
                    "final_response": str(output)
                }
            except Exception as e:
                logger.error(f"Error in single tool run: {e}")
                return {"error": str(e)}

        # Provide current time context to the agent naturally to avoid content filter triggers
        now = datetime.now()
        current_date_str = now.strftime("%A, %B %d, %Y")
        time_metadata = f"(Context: Today is {current_date_str})\n\n"
        
        # Create input state for multi-tool / graph path
        inputs = {"messages": [HumanMessage(content=time_metadata + input)]}
        
        # Invoke the graph
        result = self.graph.invoke(inputs, config=config)
        
        return result