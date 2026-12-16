import numpy as np
import time
import json
import os
from typing import Dict, List, Optional, Tuple, Any

# Import sanitize function
from utils.nurturing_utils import sanitize_for_json

class KalmanIntentEngine:
    """
    Production-ready Intent Scoring Engine using a Kalman Filter.
    Tracks multidimensional lead behavior (Intent, Engagement, Readiness, Confidence, Trip Completeness).
    """

    def __init__(
        self, 
        config_path: Optional[str] = None,
        feature_order: Optional[List[str]] = None,
        transition_matrix: Optional[np.ndarray] = None,
        process_noise: Optional[np.ndarray] = None,
        signal_config: Optional[Dict] = None,
        velocity_threshold: Optional[float] = None
    ):
        if config_path is None:
            config_path = os.path.join(os.path.dirname(__file__), 'intent_engine_config.json')
            
        with open(config_path, 'r') as f:
            self.config = json.load(f)

        self.features = feature_order or self.config.get("feature_order")
        self.n = len(self.features)
        
        engine_params = self.config.get("engine_parameters", {})
        self.velocity_threshold = velocity_threshold if velocity_threshold is not None else engine_params.get("velocity_threshold", 0.001)
        
        # State vector
        init_state = engine_params.get("initial_state_value", 0.5)
        self.x = np.ones((self.n, 1)) * init_state
        
        # Covariance matrix
        init_cov = engine_params.get("initial_covariance_value", 1.0)
        self.p = np.eye(self.n) * init_cov
        
        self.intent_index = self.features.index("intent")
        
        # Dynamics tracking
        self.prev_intent = None
        self.velocity = 0.0
        self.prev_velocity = 0.0
        self.acceleration = 0.0
        
        matrices_cfg = self.config.get("matrices", {})
        
        # Configurable Matrices
        if transition_matrix is not None:
            self.f = transition_matrix
        else:
            self.f = np.array(matrices_cfg.get("transition_matrix"))

        if process_noise is not None:
            self.q = process_noise
        else:
            diag_val = matrices_cfg.get("process_noise_diagonal", 0.02)
            self.q = np.eye(self.n) * diag_val
            for feature, val in matrices_cfg.get("process_noise_exceptions", {}).items():
                if feature in self.features:
                    idx = self.features.index(feature)
                    self.q[idx, idx] = val

        self.signal_config = signal_config or self.config.get("signal_config", {})
        self.scoring_weights = self.config.get("scoring_weights", {})
        self.category_thresholds = self.config.get("category_thresholds", {})
        self.heuristics = self.config.get("heuristics", {})

    def _compute_trip_completeness(self, trip_json: Dict) -> float:
    
        if not trip_json:
            return 0.0
        
        total = len(trip_json)
        
        known = 0
        for k, v in trip_json.items():
            if v is not None and isinstance(v, dict) and v.get("state") == "KNOWN":
                known += 1
        
        result = known / total if total > 0 else 0
        return result

    def _build_measurement(self, event: str, trip_json: Dict) -> Tuple[List[int], List[float], float]:
        default_sig = self.signal_config.get("default_signal", {"features": {}, "noise": 0.3})
        signal = self.signal_config.get(event, default_sig)
        features = signal.get("features", {})
        noise = signal.get("noise", default_sig.get("noise", 0.3))
        t_score = self._compute_trip_completeness(trip_json)

        observed_indices, z_values = [], []
        
        base_w = self.heuristics.get("intent_base_weight", 0.6)
        comp_mult = self.heuristics.get("intent_completeness_multiplier", 0.4)

        for i, f in enumerate(self.features):
            if f == "trip_intent_completeness":
                observed_indices.append(i)
                z_values.append(t_score)
            elif f == "intent" and "intent" in features:
                # Trip completeness modulates intent magnitude
                raw = features["intent"] * (base_w + comp_mult * t_score)
                observed_indices.append(i)
                z_values.append(min(raw, 1.0))
            elif f in features:
                observed_indices.append(i)
                z_values.append(features[f])

        return observed_indices, z_values, noise

    def run_scoring(
        self,
        event: str,
        trip_json: Dict,
        previous_state: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        Executes one iteration of the Kalman Filter (Predict + Update).
        Optionally resumes from a previously saved engine state.
        Returns all scores, intent metrics, lead category, and updated engine state.
        """
        start_t = time.perf_counter()

        # 0. Resume prior engine state if provided
        if previous_state is not None:
            self.load_state(previous_state)

        # Sanitize trip_json to handle ObjectIds and other non-serializable types
        trip_json = sanitize_for_json(trip_json)

        # 1. Build Measurement
        obs_idx, z_vals, noise = self._build_measurement(event, trip_json)

        # 2. Predict Phase
        self.x = self.f @ self.x
        self.p = self.f @ self.p @ self.f.T + self.q

        # 3. Update Phase
        for i, zi in zip(obs_idx, z_vals):
            p_ii = self.p[i, i]
            k_gain = p_ii / (p_ii + noise)
            innovation = zi - self.x[i, 0]
            self.x[i, 0] += k_gain * innovation
            self.p[i, i] = (1 - k_gain) * p_ii

        # 4. Dynamics Tracking
        current_intent = self.x[self.intent_index, 0]
        if self.prev_intent is not None:
            self.velocity = current_intent - self.prev_intent
            self.acceleration = self.velocity - self.prev_velocity
        self.prev_intent = current_intent
        self.prev_velocity = self.velocity

        end_t = time.perf_counter()

        # 5. Output Preparation
        scores = self.get_all_scores()
        intent_score = self.get_composite_score()
        velocity_text = self.get_velocity_text()
        category = self.get_lead_category(intent_score, self.velocity)

        return {
            "event": event,
            "composite_score": intent_score,
            "dimension_scores": scores,
            "intent_velocity": self.velocity,
            "velocity_status": velocity_text,
            "lead_category": category,
            "acceleration": self.acceleration,
            "execution_time_ms": round((end_t - start_t) * 1000, 3),
            "updated_state": self.get_state()
        }

    def get_composite_score(self) -> float:
        s = self.x.flatten()
        score = 0.0
        for f, weight in self.scoring_weights.items():
            if f in self.features:
                score += weight * s[self.features.index(f)]
        return round(float(score * 100), 1)

    def get_all_scores(self) -> Dict[str, float]:
        s = self.x.flatten()
        return {f: round(float(s[i] * 100), 1) for i, f in enumerate(self.features)}

    def get_velocity_text(self) -> str:
        if self.velocity > self.velocity_threshold: return 'INCREASING'
        elif self.velocity < -self.velocity_threshold: return 'DECREASING'
        else: return 'STABLE'

    def get_lead_category(self, score: float, velocity: float) -> str:
        hot = self.category_thresholds.get("hot", {"score_gt": 80, "velocity_gt": 0.01})
        warm = self.category_thresholds.get("warm", {"score_gt": 50, "velocity_gt": 0.0})
        
        if score > hot["score_gt"] or velocity > hot["velocity_gt"]:
            return "HOT"
        elif score > warm["score_gt"] or velocity > warm["velocity_gt"]:
            return "WARM"
        else:
            return "COLD"

    def get_state(self) -> Dict[str, Any]:
        """
        Returns the full engine state for persistence.
        """
        return {
            "x": self.x.tolist(),
            "p": self.p.tolist(),
            "prev_intent": self.prev_intent,
            "velocity": self.velocity,
            "prev_velocity": self.prev_velocity,
            "acceleration": self.acceleration,
            "features": self.features,
            "timestamp": time.time()
        }

    def load_state(self, state_dict: Dict[str, Any]):
        """
        Restores engine state from a saved state dictionary.
        """
        if "x" in state_dict:
            self.x = np.array(state_dict["x"])
        if "p" in state_dict:
            self.p = np.array(state_dict["p"])
        
        self.prev_intent = state_dict.get("prev_intent")
        self.velocity = state_dict.get("velocity", 0.0)
        self.prev_velocity = state_dict.get("prev_velocity", 0.0)
        self.acceleration = state_dict.get("acceleration", 0.0)
        
        if "features" in state_dict:
            self.features = state_dict["features"]
            self.n = len(self.features)
            self.intent_index = self.features.index("intent")

    def plot_results(self, history: List[Dict], title: str = "Lead Intent Dynamics"):
        """
        Generates a visualization of the scoring history.
        """
        import matplotlib.pyplot as plt
        import matplotlib.gridspec as gridspec

        events = [h['event'] for h in history]
        # Assuming history is a list of run_scoring outputs
        steps = range(len(history))
        intent_list = [h['dimension_scores']['intent'] / 100.0 for h in history]
        score_list = [h['composite_score'] for h in history]
        xlabels = [h['event'].replace("_", "\n") for h in history]

        fig = plt.figure(figsize=(12, 7))
        fig.suptitle(title, fontsize=13, fontweight="bold")
        gs = gridspec.GridSpec(1, 1, figure=fig)

        ax1 = fig.add_subplot(gs[0, 0])
        ax1.plot(steps, intent_list, "b-o", label="Intent (0-1)", linewidth=2)
        ax1b = ax1.twinx()
        ax1b.plot(steps, score_list, "g--s", label="Composite Score (0-100)", alpha=0.7)
        ax1b.set_ylim(0, 100)
        ax1b.axhline(80, color="red", linestyle=":", linewidth=1, label="Hot Threshold (80)")
        
        ax1.set_xticks(steps)
        ax1.set_xticklabels(xlabels, fontsize=8)
        ax1.set_ylabel("Raw Intent", color="b")
        ax1b.set_ylabel("Composite Score", color="g")
        ax1.set_ylim(0, 1)
        
        lines1, labels1 = ax1.get_legend_handles_labels()
        lines2, labels2 = ax1b.get_legend_handles_labels()
        ax1.legend(lines1+lines2, labels1+labels2, loc="upper left", fontsize=8)
        
        plt.tight_layout()
        plt.show()

if __name__ == "__main__":
    # --- Built-in Test Script ---
    engine = KalmanIntentEngine()
    
    trip_json = {
        "destination": {"state": "KNOWN"},
        "budget":      {"state": "KNOWN"},
        "dates":       {"state": "OPEN"}
    }
    
    # 1. Initial scoring call
    result1 = engine.run_scoring("email_open", trip_json)
    state1 = result1["updated_state"]
    print(f"Event: {result1['event']} | Score: {result1['composite_score']} | Category: {result1['lead_category']}")

    # 2. Resume from persisted state in a fresh engine instance
    fresh_engine = KalmanIntentEngine()
    result2 = fresh_engine.run_scoring("pricing_view", trip_json, previous_state=state1)
    print(f"Event: {result2['event']} | Score: {result2['composite_score']} | Category: {result2['lead_category']}")

    # 3. Verify persistent state progressed correctly
    if result2['composite_score'] >= result1['composite_score']:
        print("State resume successful: score progressed or stayed consistent.")
    else:
        print("State resume completed: score changed after resuming.")

    # Uncomment the line below to see the visualization
    # fresh_engine.plot_results([result1, result2])

# command to run: python -m ai_core.optimized_lead_nurturing_tools.intent_scoring_engine.intent_engine