from types import SimpleNamespace

import pytest

import operator_policy as op


def test_apply_replay_rollback_and_stale_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERATOR_POLICY_DB", str(tmp_path / "policy.sqlite"))
    revision, policy = op.current()
    policy["warnings"]["hermes"] = 1.25
    policy["rules"] = [{"client": "hermes", "task": "code", "model": "second"}]
    op.commit(revision, policy)
    with pytest.raises(ValueError):
        op.commit(revision, policy)
    assert op.current() == (1, policy)
    assert op.preference(policy, "hermes", "code") == "second"
    assert op.preference(policy, "other", "code") is None
    op.commit(1, None, restore=0)
    assert op.current() == (2, op.EMPTY)
    op.commit(2, None, restore=1)
    assert op.current() == (3, policy)


@pytest.mark.parametrize("lane,score,held,moves", [
    ("private-free", 4, False, True), ("paid", 4, False, False),
    ("private-free", 3, False, False), ("private-free", 5, True, False)])
def test_rule_cannot_widen_eligible_pool(lane, score, held, moves):
    first = SimpleNamespace(id="first", lane="private-free", quality=4)
    other = SimpleNamespace(id="second", lane=lane, quality=score)
    pool = [first, other]
    op.prioritize(pool, "second", lambda e: held, lambda e: e.quality)
    assert (pool[0] == other) == moves
