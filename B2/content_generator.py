from typing import Dict, List


class ContentGenerator:

    """
    Content Generator

    Purpose:
    Generate the final conversational response
    using:
    - focus directive
    - trip context
    - recommendations
    - channel style
    - prompt templates

    This layer performs NO decision making.

    It only converts orchestration intent
    into natural language.
    """

    def __init__(
        self,
        llm,
        prompt_templates,
        channel_map
    ):

        self.llm = llm

        self.prompt_templates = prompt_templates

        self.channel_map = channel_map

    # =====================================================
    # PUBLIC ENTRY
    # =====================================================

    def generate(
        self,
        focus_directive: Dict,
        runtime: Dict
    ) -> str:

        # -------------------------------------------------
        # INPUTS
        # -------------------------------------------------

        focus_tone = focus_directive["focus_tone"]

        target_dimension = focus_directive[
            "target_dimension"
        ]

        message_tone = focus_directive[
            "message_tone"
        ]

        constraints = focus_directive[
            "constraints"
        ]

        template = self.prompt_templates[
            focus_tone
        ]

        ti = runtime["ti_parameters"]

        plans = runtime.get(
            "recommended_plans",
            []
        )

        channel = runtime.get(
            "channel",
            "whatsapp"
        )

        # -------------------------------------------------
        # FEASIBILITY CONTEXT
        # -------------------------------------------------
        feasibility = runtime.get("feasibility", {})
        feasibility_block = ""
        if feasibility.get("status") == "ISSUE":
            feasibility_block = f"""
--------------------------------------------------
FEASIBILITY BLOCK (MANDATORY TO ADDRESS)
--------------------------------------------------
Status: {feasibility.get('status')}
Issue Detail: {feasibility.get('result')}
Checked Parameters: {', '.join(feasibility.get('check_parameters', []))}
"""

        # -------------------------------------------------
        # CONTEXT BUILDING
        # -------------------------------------------------

        known_context = self._format_known_context(
            ti
        )

        plan_context = self._format_plans(
            plans
        )

        constraint_context = (
            self._format_constraints(
                constraints
            )
        )

        channel_style = self.channel_map.get(
            channel,
            "short conversational"
        )

        # -------------------------------------------------
        # PROMPT
        # -------------------------------------------------

        user_query_block = ""
        if focus_directive.get("user_query"):
            user_query_block = f"""
--------------------------------------------------
USER'S SPECIFIC QUERY
--------------------------------------------------

"{focus_directive['user_query']}"
"""

        prompt = f"""
You are a premium travel concierge.

Your task is to generate a natural,
human conversational response.

--------------------------------------------------
OBJECTIVE
--------------------------------------------------

{template["job"].format(
    dimension=target_dimension
)}
{user_query_block}
--------------------------------------------------
MESSAGE STYLE
--------------------------------------------------

Tone:
{message_tone}

Channel Style:
{channel_style}

--------------------------------------------------
KNOWN TRIP CONTEXT
--------------------------------------------------

{known_context}

--------------------------------------------------
AVAILABLE RECOMMENDATIONS
--------------------------------------------------

{plan_context}
{feasibility_block}
--------------------------------------------------
GENERATION CONSTRAINTS
--------------------------------------------------

{constraint_context}

--------------------------------------------------
REFERENCE EXAMPLE
--------------------------------------------------

{template["example"]}

--------------------------------------------------
IMPORTANT RULES
--------------------------------------------------

- Be natural and conversational
- Avoid robotic phrasing
- Do not hallucinate plans
- Keep response concise
- Ask only when necessary
- Respect provided constraints
- Do not repeat all context back
- Sound like an expert travel advisor

Generate only the final user-facing message.
"""

        # -------------------------------------------------
        # LLM CALL
        # -------------------------------------------------

        try:

            response = self.llm.invoke(prompt)

            if hasattr(response, "content"):
                return response.content

            return str(response)

        except Exception:

            return (
                "Let me help further — "
                "could you share a bit more?"
            )

    # =====================================================
    # CONTEXT FORMATTERS
    # =====================================================

    def _format_known_context(
        self,
        ti: Dict
    ) -> str:

        """
        Extract KNOWN trip intent parameters.
        """

        rows = []

        for dimension, parameter in ti.items():

            if isinstance(parameter, dict) and parameter.get("state") == "KNOWN":

                value = parameter.get("value")

                if value:

                    rows.append(
                        f"- {dimension}: {value}"
                    )

        if not rows:
            return "No confirmed trip details yet."

        return "\n".join(rows)

    # =====================================================

    def _format_plans(
        self,
        plans: List[Dict]
    ) -> str:

        """
        Generic formatter for recommendation plans.

        Works for arbitrary plan structures.
        """

        if not plans:
            return "No recommendations available."

        formatted = []

        for idx, plan in enumerate(plans, start=1):

            rows = []

            for key, value in plan.items():

                rows.append(
                    f"{key}: {value}"
                )

            block = (
                f"Option {idx}\n"
                + "\n".join(rows)
            )

            formatted.append(block)

        return "\n\n".join(formatted)

    # =====================================================

    def _format_constraints(
        self,
        constraints: Dict
    ) -> str:

        if not constraints:
            return "No additional constraints."

        rows = []

        for key, value in constraints.items():

            rows.append(
                f"- {key}: {value}"
            )

        return "\n".join(rows)