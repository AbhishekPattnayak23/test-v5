from typing import Dict, Optional


class HITLEngine:

    """
    B2 HITL Decision Engine

    Purpose:
    Decide whether automation should stop
    and conversation should escalate to human.

    Current Supported Categories:
    1. INFORMATION_GAP
    2. AMBIGUITY
    3. OPERATIONAL_EXCEPTION
    """

    def __init__(self, config: Dict):

        # Core trip dimensions required
        # for meaningful recommendation generation
        self.core_dimensions = config.get(
            "core_dimensions",
            ["destination", "budget", "dates"]
        )

        # Consecutive stagnant turns
        # before considering escalation
        self.progress_threshold = config.get(
            "progress_threshold",
            4
        )

    # =====================================================
    # PUBLIC ENTRY
    # =====================================================

    def evaluate(self, runtime: Dict) -> Optional[Dict]:

        ti = runtime["ti_parameters"]

        recommendation = runtime["recommendation"]

        conversation = runtime["conversation"]

        feasibility = runtime["feasibility"]

        # -------------------------------------------------
        # 1. OPERATIONAL_EXCEPTION
        # -------------------------------------------------
        #
        # Trip intent is sufficiently resolved,
        # but no feasible recommendation exists.
        #
        # Example:
        # "Luxury Antarctica trip next week under 50K"
        #
        # -------------------------------------------------

        if (
            self._well_defined_trip(ti)
            and not recommendation["has_results"]
            and feasibility.get("status") != "ISSUE"
        ):

            return {
                "category_code": "OPERATIONAL_EXCEPTION",

                "reason_string":
                    "Trip intent is well defined but "
                    "no matching recommendations are available.",

                "priority_hint": "HIGH"
            }

        # -------------------------------------------------
        # 2. AMBIGUITY
        # -------------------------------------------------
        #
        # Recommendations exist,
        # but conversation is unable to converge.
        #
        # Example:
        # User keeps changing preferences
        # or remains undecided after many iterations.
        #
        # -------------------------------------------------

        open_dimensions = self._count_open_dimensions(ti)

        if (
            recommendation["has_results"]
            and open_dimensions >= 3
            and conversation.get("turns_since_progress", 0)
            >= self.progress_threshold
        ):

            return {
                "category_code": "AMBIGUITY",

                "reason_string":
                    "Conversation is unable to converge "
                    "despite multiple recommendation iterations.",

                "priority_hint": "MEDIUM"
            }

        # -------------------------------------------------
        # 3. INFORMATION_GAP
        # -------------------------------------------------
        #
        # Automation cannot continue meaningfully
        # because critical trip information
        # remains unresolved for too long.
        #
        # -------------------------------------------------

        unresolved_core = self._count_unresolved_core(ti)

        if (
            unresolved_core >= 2
            and conversation.get("turns_since_progress", 0)
            >= self.progress_threshold
        ):

            return {
                "category_code": "INFORMATION_GAP",

                "reason_string":
                    "Critical trip information remains unresolved "
                    "after repeated attempts.",

                "priority_hint": "MEDIUM"
            }

        return None

    # =====================================================
    # HELPERS
    # =====================================================

    def _state_of(self, parameter: Optional[Dict]) -> str:

        if not isinstance(parameter, dict):
            return ""

        return str(parameter.get("state", "")).upper()

    def _well_defined_trip(self, ti: Dict) -> bool:

        """
        Trip is considered sufficiently defined
        if all core dimensions are KNOWN.
        """

        for dim in self.core_dimensions:

            p = ti.get(dim)

            if self._state_of(p) != "KNOWN":
                return False

        return True

    def _count_open_dimensions(self, ti: Dict) -> int:

        """
        OPEN means:
        unresolved / exploratory / ambiguous.
        """

        return sum(
            1 for p in ti.values()
            if self._state_of(p) == "OPEN"
        )

    def _count_unresolved_core(self, ti: Dict) -> int:

        """
        Count unresolved critical dimensions.

        UNKNOWN -> not explored yet
        OPEN    -> unresolved
        IGNORE  -> deprioritized / exhausted
        """

        count = 0

        for dim in self.core_dimensions:

            p = ti.get(dim)

            if self._state_of(p) in {
                "UNKNOWN",
                "OPEN",
                "IGNORE"
            }:
                count += 1
                continue

            if p is None:
                count += 1

        return count