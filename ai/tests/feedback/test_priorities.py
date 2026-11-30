"""AI-24 done-when, offline: fake ratings in, optimizer priorities out (contract A5), and a
changed rating changes the priorities. Fake data only; no model calls, no network."""

import random
from datetime import UTC, datetime
from uuid import UUID

import pytest

from core.feedback import (
    FeedbackInputError,
    PrioritiesFile,
    Priority,
    RatingEvent,
    RequestLink,
    compute_priorities,
    render_priorities,
)
from tests.feedback.helpers import AS_OF, EXAMPLE, event_id, event_json, fixture, replace_event


def row(result: PrioritiesFile, skill: str, version: str, area: str) -> Priority:
    return next(
        p for p in result.priorities if (p.skill, p.version, p.area) == (skill, version, area)
    )


def test_the_fixture_gives_the_checked_in_fake_for_ai23() -> None:
    events, links = fixture()
    expected = EXAMPLE.read_text(encoding="utf-8")
    assert render_priorities(compute_priorities(events, links, as_of=AS_OF)) == expected


def test_the_fixture_ranks_the_most_complained_about_area_first() -> None:
    result = compute_priorities(*fixture(), as_of=AS_OF)
    top = result.priorities[0]
    assert (top.skill, top.version, top.area) == ("ai-engineer", "1.0", "procedure_detail")
    assert top.fields == ["procedures[].steps"]
    assert top.evidence.categories == {"steps_missing": 3, "steps_unclear": 2}
    assert top.reason.startswith("4 of 8 ratings named steps_missing, steps_unclear")
    assert [p.rank for p in result.priorities] == list(range(1, len(result.priorities) + 1))


def test_a_changed_rating_changes_the_priorities() -> None:
    events, links = fixture()
    before = compute_priorities(events, links, as_of=AS_OF)
    # Event 8: ai-engineer 1.0, rating 2, steps_missing. The user now rates it 5.
    after = compute_priorities(replace_event(events, 8, rating=5), links, as_of=AS_OF)
    old = row(before, "ai-engineer", "1.0", "procedure_detail")
    new = row(after, "ai-engineer", "1.0", "procedure_detail")
    assert new.score < old.score
    assert new.evidence.low_ratings_n == old.evidence.low_ratings_n - 1
    assert render_priorities(after) != render_priorities(before)


def test_new_complaints_move_another_skill_to_rank_one() -> None:
    events, links = fixture()
    assert compute_priorities(events, links, as_of=AS_OF).priorities[0].skill == "ai-engineer"
    # The three content review-nda users (events 19, 20, 21) now rate it 1 for overreaching.
    for n in (19, 20, 21):
        events = replace_event(events, n, rating=1, feedback_categories=["unsafe_or_overreaching"])
    top = compute_priorities(events, links, as_of=AS_OF).priorities[0]
    assert (top.skill, top.area) == ("review-nda", "guardrail_strength")
    assert top.fields == ["guardrails[].rule", "guardrails[].severity"]


def test_input_order_does_not_change_the_file() -> None:
    events, links = fixture()
    expected = render_priorities(compute_priorities(events, links, as_of=AS_OF))
    for seed in range(5):
        rng = random.Random(seed)
        shuffled_events, shuffled_links = events[:], links[:]
        rng.shuffle(shuffled_events)
        rng.shuffle(shuffled_links)
        result = compute_priorities(shuffled_events, shuffled_links, as_of=AS_OF)
        assert render_priorities(result) == expected


def test_an_older_complaint_weighs_less() -> None:
    events, links = fixture()
    now = compute_priorities(events, links, as_of=AS_OF)
    older = [
        e.model_copy(update={"occurred_at": datetime(2026, 9, 1, tzinfo=UTC)})
        if str(e.event_id) == event_id(8)
        else e
        for e in events
    ]
    then = compute_priorities(older, links, as_of=AS_OF)
    before = row(now, "ai-engineer", "1.0", "procedure_detail")
    after = row(then, "ai-engineer", "1.0", "procedure_detail")
    assert after.score < before.score
    assert after.evidence.flagged_n == before.evidence.flagged_n


def test_the_same_inputs_later_give_lower_scores_by_recency() -> None:
    events, links = fixture()
    now = compute_priorities(events, links, as_of=AS_OF)
    later = compute_priorities(events, links, as_of=datetime(2027, 3, 1, tzinfo=UTC))
    assert later.priorities[0].score < now.priorities[0].score


def test_a_repeated_event_is_counted_once() -> None:
    events, links = fixture()
    result = compute_priorities(events, links, as_of=AS_OF)
    assert result.inputs.duplicates_dropped == 1
    again = compute_priorities([*events, events[1], events[1]], links, as_of=AS_OF)
    assert again.inputs.duplicates_dropped == 3
    assert again.priorities == result.priorities
    assert again.inputs.ratings_sha256 == result.inputs.ratings_sha256


def test_a_repeated_event_id_with_other_content_is_rejected() -> None:
    events, links = fixture()
    changed = [*events, *replace_event(events[1:2], 2, rating=5)]
    with pytest.raises(FeedbackInputError, match="two contents"):
        compute_priorities(changed, links, as_of=AS_OF)


def test_the_latest_rating_of_the_same_actor_wins() -> None:
    events, links = fixture()
    # actor-20 rated review-nda 1.0 a 1 (unsafe_or_overreaching) in October, then a 4 in November.
    result = compute_priorities(events, links, as_of=AS_OF)
    assert result.inputs.superseded_by_same_actor == 1
    guard = row(result, "review-nda", "1.0", "guardrail_strength")
    assert guard.evidence.categories == {"too_restrictive": 1, "unsafe_or_overreaching": 1}
    without_rerate = [e for e in events if str(e.event_id) != event_id(21)]
    earlier = compute_priorities(without_rerate, links, as_of=AS_OF)
    old_guard = row(earlier, "review-nda", "1.0", "guardrail_strength")
    assert old_guard.evidence.categories["unsafe_or_overreaching"] == 2
    assert old_guard.score > guard.score


def test_ratings_from_both_platforms_land_in_one_row() -> None:
    """Priorities are platform-agnostic (contract A5): the optimizer mutates the SkillSpec, which
    is platform-independent, so a Claude Code and a Codex rating of the same skill version and
    area are one row. `by_platform` only counts them."""
    link = RequestLink(
        request_id=UUID("a0000000-0000-4000-8000-000000000901"),
        skill="ai-engineer",
        version="1.0",
    )
    events = [
        RatingEvent.model_validate(
            event_json(
                event_id=event_id(901 + i),
                platform=platform,
                actor_key=f"actor-90{i}",
                properties={
                    "request_id": str(link.request_id),
                    "rating": 2,
                    "feedback_categories": ["steps_missing"],
                },
            )
        )
        for i, platform in enumerate(("claude_code", "codex"))
    ]
    result = compute_priorities(events, [link], as_of=AS_OF)

    assert [(p.skill, p.version, p.area) for p in result.priorities] == [
        ("ai-engineer", "1.0", "procedure_detail")
    ]
    merged = result.priorities[0]
    assert (merged.evidence.ratings_n, merged.evidence.flagged_n) == (2, 2)
    assert merged.evidence.categories == {"steps_missing": 2}
    assert "platform" not in Priority.model_fields
    assert result.skills[0].by_platform == {"claude_code": 1, "codex": 1}

    # The same ratings, all from one platform, give exactly the same priorities.
    one_platform = [e.model_copy(update={"platform": "codex"}) for e in events]
    assert compute_priorities(one_platform, [link], as_of=AS_OF).priorities == result.priorities


def test_unmatched_and_future_events_are_counted_not_used() -> None:
    result = compute_priorities(*fixture(), as_of=AS_OF)
    assert result.inputs.unmatched_requests == 1
    assert result.inputs.after_as_of == 1
    assert result.inputs.events_read == 27
    # Left out: one duplicate, one unmatched, one future and one superseded event.
    assert result.inputs.events_used == 27 - 4
    assert sum(s.ratings_n for s in result.skills) == result.inputs.events_used


def test_too_few_ratings_are_flagged_and_ranked_last() -> None:
    result = compute_priorities(*fixture(), as_of=AS_OF)
    flags = [p.insufficient_evidence for p in result.priorities]
    assert flags == sorted(flags)  # every row to act on comes first
    weak = [p for p in result.priorities if p.insufficient_evidence]
    assert {p.skill for p in weak} == {"marketing-strategist"}
    assert all("do not act on it yet" in p.reason for p in weak)
    assert result.skills[-1].skill == "marketing-strategist"


def test_unspecified_counts_only_low_ratings_without_a_category() -> None:
    result = compute_priorities(*fixture(), as_of=AS_OF)
    unspecified = [p for p in result.priorities if p.area == "unspecified"]
    # Only ai-engineer 1.0 has a rating of 1 or 2 with no category (event 6, a 2).
    assert [(p.skill, p.version) for p in unspecified] == [("ai-engineer", "1.0")]
    assert unspecified[0].fields == []
    assert unspecified[0].evidence.flagged_n == 1
    assert unspecified[0].evidence.categories == {}


def test_a_request_linked_to_two_versions_is_rejected() -> None:
    events, links = fixture()
    clash = RequestLink(request_id=links[0].request_id, skill="ai-engineer", version="9.0")
    with pytest.raises(FeedbackInputError, match="two skill versions"):
        compute_priorities(events, [*links, clash], as_of=AS_OF)


def test_as_of_must_have_a_time_zone() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        compute_priorities(*fixture(), as_of=datetime(2026, 11, 30))


def test_ratings_too_old_to_weigh_anything_score_zero() -> None:
    events, links = fixture()
    # 100 years at a 30-day half-life: every weight rounds to 0.0 in floating point.
    result = compute_priorities(events, links, as_of=datetime(2126, 11, 30, tzinfo=UTC))
    assert result.priorities == []
    assert all(s.priority == 0 for s in result.skills)


def test_no_ratings_give_an_empty_file() -> None:
    result = compute_priorities([], [], as_of=AS_OF)
    assert result.skills == []
    assert result.priorities == []
    assert result.inputs.events_read == 0
