"""Offline ranking experiment. The caller supplies gateway-approved groups."""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Candidate:
    route_id: str
    estimated_cost_microusd: int
    quality: int


Groups = tuple[tuple[Candidate, ...], ...]
Scorer = Callable[[tuple[Candidate, ...]], Mapping[str, int | float]]


@dataclass(frozen=True, slots=True)
class RankingResult:
    groups: Groups
    fallback_reason: str | None = None


def rank_eligible(groups: Groups, scorer: Scorer | None) -> RankingResult:
    """Order inside each group, or return the entire original order on failure.

    The gateway must decide eligibility and group boundaries before calling
    this contract. An approved pin can occupy its own leading singleton group.
    The scorer receives route facts only. No request text or credentials cross
    this interface. A scorer is a trusted local callable for offline trials.
    """
    if scorer is None:
        return RankingResult(groups)

    route_ids = [candidate.route_id for group in groups for candidate in group]
    if len(set(route_ids)) != len(route_ids):
        return RankingResult(groups, "duplicate_route")

    ranked = []
    for group in groups:
        if len(group) < 2:
            ranked.append(group)
            continue

        try:
            scores = scorer(group)
        except Exception:
            return RankingResult(groups, "scorer_error")

        try:
            ranked_group = _order_group(group, scores)
        except (KeyError, TypeError, ValueError, OverflowError):
            return RankingResult(groups, "invalid_scores")
        ranked.append(ranked_group)

    return RankingResult(tuple(ranked))


def _order_group(
    group: tuple[Candidate, ...], scores: Mapping[str, int | float]
) -> tuple[Candidate, ...]:
    if not isinstance(scores, Mapping) or len(scores) != len(group):
        raise ValueError("A score is required for each candidate")

    if scores.keys() != {candidate.route_id for candidate in group}:
        raise ValueError("Scores must match the group's candidate IDs")

    scored = []
    for candidate in group:
        score = scores[candidate.route_id]
        if type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError("Scores must be finite numbers")
        scored.append((candidate, score))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return tuple(candidate for candidate, _ in scored)
