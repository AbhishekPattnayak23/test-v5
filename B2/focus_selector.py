from typing import Dict


class FocusSelector:

    """
    Focus Selector

    Purpose:
    Decide what the next conversational objective should be.

    Output:
    Structured focus directive for Content Generator.

    Examples:
    - direct_elicitation
    - indirect_elicitation
    - guided_narrowing
    - present
    - bridge
    - drive
    - respond
    """

    def __init__(
        self,
        priority_order,
        thresholds
    ):

        self.priority_order = priority_order
        self.thresholds = thresholds

    # =====================================================
    # PUBLIC ENTRY
    # =====================================================

    def determine(self, runtime: Dict):

        phase = runtime["phase"]

        query = runtime.get("user_query", None)

        nurturing_state = runtime["nurturing_state"]

        ti = runtime["ti_parameters"]
        recommendation = runtime["recommendation"]

        intent = runtime["intent"]

        conversation = runtime["conversation"]

        feasibility = runtime["feasibility"]

        has_results = recommendation["has_results"]

        # -------------------------------------------------
        # PLAN PHASE OVERRIDES
        # -------------------------------------------------

        if phase == "PLAN":

            # ---------------------------------------------
            # User explicitly asks something
            # ---------------------------------------------

            if conversation.get("last_message_type") in [
                "question",
                "ack"
            ]:

                return self._build_focus(
                    tone="respond",
                    dimension=conversation.get(
                        "last_message_dimension"
                    ),
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

            # ---------------------------------------------
            # User asks to modify recommendation
            # ---------------------------------------------

            if (
                conversation.get("last_message_type")
                == "change_request"
                and has_results
            ):

                return self._build_focus(
                    tone="present",
                    dimension=None,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

        # -------------------------------------------------
        # DISCOVER PHASE
        # -------------------------------------------------

        if phase == "DISCOVER":

            # ---------------------------------------------
            # INSPIRE MODE
            # ---------------------------------------------

            if (
                nurturing_state == "INSPIRE"
                and self._has_open_or_unknown(ti)
            ):

                dimension = self._get_priority_dimension(
                    ti,
                    conversation
                )

                return self._build_focus(
                    tone="indirect_elicitation",
                    dimension=dimension,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

            # ---------------------------------------------
            # NORMAL DISCOVERY
            # ---------------------------------------------

            if nurturing_state == "NONE":

                dimension = self._get_priority_dimension(
                    ti,
                    conversation
                )

                return self._build_focus(
                    tone="direct_elicitation",
                    dimension=dimension,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

            # ---------------------------------------------
            # NARROWING MODE
            # ---------------------------------------------

            if (
                nurturing_state == "NARROW"
                and self._count_open_dimensions(ti) >= 2
            ):

                dimension = self._get_priority_dimension(
                    ti,
                    conversation
                )

                return self._build_focus(
                    tone="guided_narrowing",
                    dimension=dimension,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

        # -------------------------------------------------
        # PLAN PHASE
        # -------------------------------------------------

        if phase == "PLAN":

            # ---------------------------------------------
            # First recommendation presentation
            # ---------------------------------------------

            if (
                conversation.get("is_first_turn_in_phase")
                and has_results
            ):

                return self._build_focus(
                    tone="present",
                    dimension=None,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

            # ---------------------------------------------
            # Feasibility issue / no recommendations
            # ---------------------------------------------

            if (
                not has_results
                or feasibility["status"] == "ISSUE"
            ):

                dimension = (
                    "destination"
                    if feasibility["status"] == "ISSUE"
                    else "budget"
                )

                return self._build_focus(
                    tone="bridge",
                    dimension=dimension,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

            # ---------------------------------------------
            # Conversation stagnating
            # ---------------------------------------------

            if (
                intent["velocity"] in [
                    "DECREASING",
                    "STABLE"
                ]
                and conversation.get(
                    "turns_since_progress",
                    0
                ) >= 2
            ):

                dimension = self._get_priority_dimension(
                    ti,
                    conversation
                )

                return self._build_focus(
                    tone="drive",
                    dimension=dimension,
                    nurturing_state=nurturing_state,
                    ti=ti,
                    conversation=conversation,
                    has_results=has_results,
                    feasibility=feasibility,
                    query=query
                )

        # -------------------------------------------------
        # FALLBACK
        # -------------------------------------------------

        return self._build_focus(
            tone="respond",
            dimension=None,
            nurturing_state=nurturing_state,
            ti=ti,
            conversation=conversation,
            has_results=has_results,
            feasibility=feasibility,
            query=query
        )

    # =====================================================
    # FOCUS BUILDER
    # =====================================================

    def _build_focus(
        self,
        tone,
        dimension,
        nurturing_state,
        ti,
        conversation,
        has_results,
        feasibility,
        query=None
    ):

        return {

            "focus_tone": tone,

            "target_dimension": dimension,
            
            "user_query": query if query is not None else conversation.get("last_user_message"),

            "message_tone": self._map_message_tone(
                nurturing_state
            ),

            "constraints": self._build_constraints(
                nurturing_state,
                dimension,
                ti,
                conversation,
                has_results,
                feasibility
            )
        }

    # =====================================================
    # CONSTRAINTS
    # =====================================================

    def _build_constraints(
        self,
        nurturing_state,
        dimension,
        ti,
        conversation,
        has_results,
        feasibility
    ):

        constraints = {}

        # -------------------------------------------------
        # INSPIRE MODE
        # -------------------------------------------------

        if nurturing_state == "INSPIRE":

            constraints.update({
                "max_asks": 0,
                "option_framing": True
            })

        # -------------------------------------------------
        # NARROW MODE
        # -------------------------------------------------

        if nurturing_state == "NARROW":

            constraints.update({
                "max_options": 3,
                "single_dimension": True
            })

        # -------------------------------------------------
        # NO PRESENTATION
        # -------------------------------------------------

        if not has_results:

            constraints["no_presentation"] = True

        # -------------------------------------------------
        # FEASIBILITY ISSUE
        # -------------------------------------------------

        if feasibility["status"] == "ISSUE":

            constraints["must_surface_issue"] = True

        return constraints

    # =====================================================
    # HELPERS
    # =====================================================

    def _get_priority_dimension(
        self,
        ti,
        conversation
    ):

        """
        Select next best unresolved dimension.
        """

        for dimension in self.priority_order:

            p = ti.get(
                dimension,
                {"state": "UNKNOWN"}
            )

            state = p.get("state", "").lower()
            
            if state in [
                "unknown",
                "open"
            ]:

                if (
                    conversation.get(
                        "last_asked_dimension"
                    ) != dimension
                ):

                    return dimension

        return None

    def _has_open_or_unknown(self, ti):

        for p in ti.values():
            # Skip non-dict values (e.g., is_booking_confirmed: None, current_turn: 1, etc.)
            if not isinstance(p, dict):
                continue
            
            state = p.get("state", "").lower()
            
            if state in ["unknown", "open"]:
                return True

        return False

    def _count_open_dimensions(self, ti):

        count = 0
        for p in ti.values():
            # Skip non-dict values
            if not isinstance(p, dict):
                continue
            
            state = p.get("state", "").lower()
            if state == "open":
                count += 1
        
        return count

    def _map_message_tone(
        self,
        nurturing_state
    ):

        return {
            "INSPIRE": "curious_and_spacious",
            "NARROW": "structured_and_helpful",
            "NONE": "direct_and_warm"
        }.get(
            nurturing_state,
            "direct_and_warm"
        )