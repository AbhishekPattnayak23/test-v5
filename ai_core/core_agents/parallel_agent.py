import asyncio
import logging
import json
from datetime import datetime, timezone
from typing import List, Any, Dict, Optional
from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage

# Import existing tools for type checking and instantiation
# Note: Add other tools here as they are implemented


logger = logging.getLogger(__name__)

class ToolRecommendation(BaseModel):
    primary_tools: List[str] = Field(..., description="Tools directly needed to solve the user's specific request.")
    dependent_tools: List[str] = Field(..., description="Tools needed for background context, logging, or state updates.")
    runtime_params: Dict[str, Any] = Field(default_factory=dict, description="Generic runtime flags (e.g., {'use_web_search': True}).")

class ParallelAgentOutput(BaseModel):
    chat_response: str
    next_best_action: str
    engagement_type: str
    agentic_workflow: str

class ParallelAgent:
    """
    Generic ParallelAgent:
    Orchestrates any set of tools provided in the agent_schema.
    Categorizes tools into Primary/Dependent sets and runs them concurrently.
    """
    def __init__(self, llm: Any, agent_schema: dict, instructor_client: Any):
        self.llm = llm
        self.llm_client = instructor_client
        self.agent_name = agent_schema.get("agent_name", "AI Assistant")
        self.agent_description = agent_schema.get("agent_description", "A professional AI agent.")
        self.orchestration_rules = agent_schema.get("orchestration_rules", "Orchestrate tools to assist the user efficiently.")
        
        # 1. Dynamic Tool Discovery
        from ai_core.core_agents.agent import lead_nurturing_tools  # Map to your project's tool registry
        tools_definitions = agent_schema.get("tools", [])
        
        self.tool_instances = {}
        self.tool_metadata = {}    # Descriptions for the planner

        for tool_def in tools_definitions:
            tool_name = tool_def.get("tool")
            tool_config = tool_def.get("enterprise_knowledge") or tool_def.get("config", {})
            
            tool_class = lead_nurturing_tools.get(tool_name)
            if tool_class:
                instance = tool_class(agent_object=self, ep_knowledge=tool_config)
                self.tool_instances[tool_name] = instance
                self.tool_metadata[tool_name] = tool_class.__doc__ or f"Tool for {tool_name}"
        
        # 2. Agent Context (Generic State)
        self.history = []            # Raw sliding window
        self.agent_context = ""    # Compressed session context

    def run(self, input_str: str, config: dict = None) -> Any:
        try:
            # Check if an event loop is already running
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop and loop.is_running():
                # If in a running loop (like FastAPI), we must return the coroutine 
                # or create a task. But for direct compatibility with the existing Agent.run() 
                # which is used synchronously in many places, we provide this helper.
                return asyncio.run_coroutine_threadsafe(self._execute_async(input_str, config), loop).result()
            
            return asyncio.run(self._execute_async(input_str, config))
        except Exception as e:
            logger.exception("Error in ParallelAgent.run")
            return f"Error: {str(e)}"

    async def execute(self, input_str: str, config: dict = None) -> str:
        """Awaitable version of run() for use in async contexts."""
        return await self._execute_async(input_str, config)

    async def _execute_async(self, input_str: str, config: dict = None) -> str:
        start_time = datetime.now(timezone.utc)
        
        # 1. Parse Input
        try:
            input_data = json.loads(input_str)
            user_message = input_data.get("event_data", input_str)
        except:
            input_data = {"event_data": input_str}
            user_message = input_str

        # 2. Sliding Window Context (Short-Term)
        # We use our own warm memory if it exists (reused across turns in Agent Store)
        recent_history = self.history[-4:] if self.history else []
        history_str = "\n".join([f"{h['role'].upper()}: {h['content']}" for h in recent_history])

        # 3. Agentic Workflow Generation
        tool_descriptions = "\n".join([f"- {name}: {desc}\n" for name, desc in self.tool_metadata.items()])
        workflow_prompt = f"""
        You are the 'Agentic Workflow' engine for '{self.agent_name}'.
        DESCRIPTION: {self.agent_description}
        
        RULES:
        {self.orchestration_rules}
        
        AVAILABLE TOOLS:
        {tool_descriptions}

        CONVERSATION HISTORY:
        {history_str}

        USER MESSAGE: "{user_message}"

        TASKS:
        1. Select Primary tools: Tools directly needed to solve the user's specific request.
        2. Select Dependent tools: Background tools for context, journey tracking, or state updates.
        3. Set runtime_params: Arguments for tools.

        NOTE: If the USER MESSAGE is a simple greeting (e.g., 'Hi', 'Hello', 'How are you?'), no tools are necessary. Return empty lists for tools.

        RETURN JSON: {{"primary_tools": [], "dependent_tools": [], "runtime_params": {{}}}}
        """
        
        try:
            plan = self.llm_client.chat.completions.create(
                model="gpt-4.1-mini",
                messages=[{"role": "system", "content": f"You are the Agentic Workflow generator for {self.agent_name}."}, {"role": "user", "content": workflow_prompt}],
                response_model=ToolRecommendation
            )
            logger.info(f"\n{'#'*40}\n[AGENTIC WORKFLOW DECISION]\n"
                        f"PRIMARY:   {plan.primary_tools}\n"
                        f"DEPENDENT: {plan.dependent_tools}\n"
                        f"PARAMS:    {plan.runtime_params}\n"
                        f"{'#'*40}")
        except Exception as e:
            logger.warning(f"Workflow generation failed: {e}")
            plan = ToolRecommendation(primary_tools=[], dependent_tools=["LeadProfiling"], runtime_params={})

        # 3. Speculative Tool Dispatch (Parallel)
        loop = asyncio.get_event_loop()
        tasks = []
        ordered_tool_names = []

        # All tools identified by planner
        all_tools = list(set(plan.primary_tools + plan.dependent_tools))
        
        for tool_name in all_tools:
            instance = self.tool_instances.get(tool_name)
            if not instance: continue
            
            # GENERIC ARGUMENT RESOLUTION
            import inspect
            sig = inspect.signature(instance.run)
            params = sig.parameters
            
            args = []
            kwargs = {}
            
            # Auto-map based on common patterns and planner params
            for p_name, p_obj in params.items():
                if p_name in plan.runtime_params:
                    kwargs[p_name] = plan.runtime_params[p_name]
                elif p_name in ["email", "user_id", "lead_email"]:
                    kwargs[p_name] = input_data.get("email") or input_data.get("user_id")
                elif p_name in ["query", "event_data", "message", "input_str"]:
                    kwargs[p_name] = plan.runtime_params.get("query") or user_message
                elif p_obj.default is not inspect.Parameter.empty:
                    continue # Use default
            
            tasks.append(loop.run_in_executor(None, lambda i=instance, k=kwargs: i.run(**k)))
            ordered_tool_names.append(tool_name)

        # TRIGGER PARALLEL EXECUTION
        results_list = await asyncio.gather(*tasks) if tasks else []
        tool_results = dict(zip(ordered_tool_names, results_list))

        # 4. Auto-Context Absorption (Memory)
        for name, res in tool_results.items():
            if res and hasattr(res, 'tool_output') and res.tool_output:
                out_dict = res.tool_output.dict() if hasattr(res.tool_output, 'dict') else res.tool_output.model_dump() if hasattr(res.tool_output, 'model_dump') else {}
                # Look for any summary-like field to update agent context
                potential_memory = out_dict.get("updated_profile_summary") or out_dict.get("semantic_summary") or out_dict.get("summary") or out_dict.get("agent_state")
                if potential_memory:
                    self.agent_context = potential_memory

        # 5. Master Brain Nurturing Synthesis
        context_data = ""
        for name, res in tool_results.items():
            if res and hasattr(res, 'tool_output'):
                out = res.tool_output.dict() if hasattr(res.tool_output, 'dict') else res.tool_output.model_dump() if hasattr(res.tool_output, 'model_dump') else res.tool_output
                context_data += f"\n[{name} RESULTS]:\n{json.dumps(out, default=str, indent=2)}\n"

        synthesis_prompt = f"""
        YOU ARE: {self.agent_name}
        DESCRIPTION: {self.agent_description}
        
        USER MESSAGE: "{user_message}"
        
        SHORT-TERM CONTEXT (CHAT HISTORY):
        {history_str}

        LONG-TERM CONTEXT (AGENT STATE):
        {self.agent_context}

        REAL-TIME TOOL DATA:
        {context_data}
        
        YOUR MISSION:
        1. Primary Response: Answer the user's message using the REAL-TIME TOOL DATA.
        2. Journey Decision (Next Best Action): Think about the user's current stage. If they have confirmed a trip or show high intent, set next_best_action to 'handoff_to_sales' or 'booking_confirmed'.
        3. Continuity: Use AGENT STATE and CHAT HISTORY to ensure the conversation feels natural and personalized.
        4. Structured Logic: 
           - 'agentic_workflow': Describe the reasoning process you just followed.
           - 'engagement_type': Categorize this interaction (e.g., 'Inquiry', 'Confirmation', 'Exploration').
           - 'next_best_action': The strategic next step in the user journey.
        5. Efficiency: Be concise, expert, and proactive.
        6. Dont write long responses, be short and to the point.
        """

        final_response = self.llm_client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[
                {"role": "system", "content": f"You are {self.agent_name}. {self.agent_description}"}, 
                {"role": "user", "content": synthesis_prompt}
            ],
            response_model=ParallelAgentOutput
        )

        # Update persistent short-term history window in this agent instance
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": final_response.chat_response})
        if len(self.history) > 10: self.history = self.history[-10:]

        total_latency = (datetime.now(timezone.utc) - start_time).total_seconds()
        logger.info(f"[ParallelAgent] {ordered_tool_names} executed in {total_latency:.2f}s")
        
        return final_response.chat_response
