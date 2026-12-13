"""Priority-driven SkillSpec optimization (AI-23).

The optimizer consumes the versioned priorities file produced by AI-24. See
docs/ai/ratings-priorities.md for the input contract and ordering rules.
"""

from core.optimizer.candidate import CandidateValidationError, validate_candidate
from core.optimizer.generate import CandidateResult, generate_candidate
from core.optimizer.priorities import (
    OptimizationPlan,
    OptimizationWorkItem,
    OptimizerInputError,
    load_priorities,
    plan_optimization,
)

__all__ = [
    "CandidateValidationError",
    "validate_candidate",
    "CandidateResult",
    "generate_candidate",
    "OptimizationPlan",
    "OptimizationWorkItem",
    "OptimizerInputError",
    "load_priorities",
    "plan_optimization",
]
