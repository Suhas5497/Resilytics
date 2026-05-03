from app.services.engines.capital_optimizer import CapitalAllocationOptimizer
from app.services.engines.elite_optimizer import EliteRobustOptimizer
from app.services.engines.adaptive_engine import BayesianAdaptiveModel
from app.services.engines.forward_decision_engine import ScoreComponents


class DecisionOrchestrator:

    def __init__(self, baseline_scores: ScoreComponents):
        self.baseline = baseline_scores
        self.adaptive_model = BayesianAdaptiveModel()

    def run_simple_optimization(self):
        optimizer = CapitalAllocationOptimizer(self.baseline)
        return optimizer.optimize_budget_shift()

    def run_elite_optimization(self):
        optimizer = EliteRobustOptimizer(
            baseline=self.baseline,
            adaptive_model=self.adaptive_model,
        )
        return optimizer.optimize()