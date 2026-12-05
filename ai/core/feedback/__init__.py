"""SkillForge feedback (Track A): user ratings in, optimizer priorities out (AI-24, contract A5).

    from core.feedback import load_events, load_requests, compute_priorities, render_priorities

The optimizer (AI-23, Track B) reads the priorities file this package writes; its format is
contract A5 (= B4). Track A owns this folder. See docs/ai/ratings-priorities.md.
"""

from core.feedback.priorities import (
    SETTINGS_PATH,
    PrioritySettings,
    compute_priorities,
    load_events,
    load_requests,
    load_settings,
    render_priorities,
    spec_field_exists,
)
from core.feedback.types import (
    AREAS,
    FEEDBACK_CATEGORIES,
    FORMAT_VERSION,
    SCHEMA_ID,
    Area,
    Evidence,
    FeedbackCategory,
    FeedbackInputError,
    InputSummary,
    PrioritiesFile,
    Priority,
    RatingEvent,
    RatingProperties,
    RequestLink,
    SkillSummary,
)

__all__ = [
    "AREAS",
    "FEEDBACK_CATEGORIES",
    "FORMAT_VERSION",
    "SCHEMA_ID",
    "SETTINGS_PATH",
    "Area",
    "Evidence",
    "FeedbackCategory",
    "FeedbackInputError",
    "InputSummary",
    "PrioritiesFile",
    "Priority",
    "PrioritySettings",
    "RatingEvent",
    "RatingProperties",
    "RequestLink",
    "SkillSummary",
    "compute_priorities",
    "load_events",
    "load_requests",
    "load_settings",
    "render_priorities",
    "spec_field_exists",
]
