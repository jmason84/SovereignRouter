# Sovereign Router 2.0 offline ranker prototype

The gateway supplies ordered groups of eligible candidates and owns every group
boundary. A scorer sees one immutable group at a time and receives route ID,
estimated cost in microdollars, and quality. Higher scores sort first. Ties keep
gateway order. An eligible pin can be held in a leading singleton without
calling the scorer. A missing scorer preserves the baseline. Missing, extra,
duplicate, or invalid data and scorer errors preserve the whole gateway order,
with a bounded fallback reason.

This is a research seam for trusted local scorers. It is outside the gateway,
does not make network calls, and has no transport, prompt, credential, or
production configuration dependencies. The caller remains responsible for
eligibility, pin validation, policy ordering, breaker/holdout grouping, and
bounded execution for any future external scorer. Before integration, capture
golden behavior and decide which reorderings are authorized inside each group.

Run from the repository root with Python 3.12:

```sh
python -m unittest discover -s tests -p test_offline_ranker.py -v
python -m compileall -q tools/router_research tests/test_offline_ranker.py
```

All eight tests passed. They cover the identity baseline, intra-group order,
ties, scorer inputs and approved pin position, empty groups, score validation,
fallback on scorer errors, and duplicate route IDs across groups. The test
scorer and route IDs are synthetic. This does not measure inference cost,
task success, or latency, and does not exercise the live gateway.

The existing 180 synthetic decision fixtures in
`tests/golden/golden_set.json` and `tools/golden_replay.py` are the next
regression layer. Reuse them against an isolated gateway with a frozen registry
and policy fixture. Separately exercise transport with scripted upstream
responses for pre-commit failure, post-commit interruption, tool-call
buffering and bounded attempts. Report task outcomes and inference economics
only after a controlled execution benchmark.
