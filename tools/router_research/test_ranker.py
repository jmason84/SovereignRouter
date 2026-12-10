import math
import unittest
from unittest.mock import Mock

from tools.router_research.ranker import Candidate, rank_eligible


class RankEligibleTest(unittest.TestCase):
    def setUp(self):
        self.free = (
            Candidate("free-a", estimated_cost_microusd=0, quality=3),
            Candidate("free-b", estimated_cost_microusd=0, quality=4),
        )
        self.paid = (
            Candidate("paid-a", estimated_cost_microusd=12, quality=4),
            Candidate("paid-b", estimated_cost_microusd=15, quality=5),
        )
        self.groups = (self.free, self.paid)

    def test_disabled_ranker_preserves_gateway_order(self):
        result = rank_eligible(self.groups, scorer=None)
        self.assertEqual(result.groups, self.groups)
        self.assertIsNone(result.fallback_reason)

    def test_scores_reorder_only_inside_policy_groups(self):
        result = rank_eligible(
            self.groups,
            scorer=lambda rows: {row.route_id: row.quality for row in rows},
        )
        self.assertEqual(result.groups, (self.free[::-1], self.paid[::-1]))

    def test_ties_preserve_gateway_order(self):
        result = rank_eligible(
            self.groups,
            scorer=lambda rows: dict.fromkeys((row.route_id for row in rows), 0),
        )
        self.assertEqual(result.groups, self.groups)

    def test_only_caller_approved_candidates_reach_scorer(self):
        scorer = Mock(return_value={"free-a": 2, "free-b": 1})
        pinned = Candidate("approved-pin", 80, 5)
        result = rank_eligible(((pinned,), (), self.free), scorer=scorer)
        scorer.assert_called_once_with(self.free)
        self.assertEqual(result.groups, ((pinned,), (), self.free))

    def test_no_work_for_empty_or_singleton_groups(self):
        scorer = Mock()
        self.assertEqual(rank_eligible((), scorer).groups, ())
        self.assertEqual(rank_eligible(((),), scorer).groups, ((),))
        scorer.assert_not_called()

    def test_invalid_score_response_preserves_entire_legacy_order(self):
        invalid = (
            {"paid-a": 0},
            {"paid-a": 0, "disabled-route": 99},
            {"paid-a": 0, "paid-b": 1, "premium-route": 99},
            {"paid-a": 0, "paid-b": math.nan},
            {"paid-a": 0, "paid-b": math.inf},
            {"paid-a": 0, "paid-b": True},
            {"paid-a": 0, "paid-b": "99"},
            {"paid-a": 0, "paid-b": 10**1000},
            [("paid-a", 0), ("paid-b", 99)],
        )
        for scores in invalid:
            with self.subTest(scores=scores):
                scorer = Mock(side_effect=[{"free-a": 0, "free-b": 1}, scores])
                result = rank_eligible(self.groups, scorer)
                self.assertEqual(result.groups, self.groups)
                self.assertEqual(result.fallback_reason, "invalid_scores")

    def test_scorer_error_does_not_propagate_or_publish_partial_order(self):
        scorer = Mock(side_effect=[
            {"free-a": 0, "free-b": 1},
            RuntimeError("fixture detail omitted from result"),
        ])
        result = rank_eligible(self.groups, scorer)
        self.assertEqual(result.groups, self.groups)
        self.assertEqual(result.fallback_reason, "scorer_error")

    def test_duplicate_route_across_groups_falls_back_before_scoring(self):
        scorer = Mock()
        baseline = (self.free, (self.free[0],))
        result = rank_eligible(baseline, scorer)
        self.assertEqual(result.groups, baseline)
        self.assertEqual(result.fallback_reason, "duplicate_route")
        scorer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
