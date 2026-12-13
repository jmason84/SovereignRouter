# Golden replay acceptance and live readback, December 13, 2026

The authenticated operator console showed active policy revision **0**, no configured warning or routing override rows, **169 requests today**, **11,496,651 tokens today**, and an online metrics exporter. These are dashboard counters at the time of the Mountain-time readback. No settings were changed.

## Offline classifier and gate

The existing frozen 180-case fixture set, asserted classes and lanes, synthetic client template, versioned 170-record registry, fixed replay clock, and network tripwires remained intact. Requested deliverables now take precedence over incidental subject terms for explicit prose and JSON transformations. The classifier recognizes supported coding and reasoning intents, operational phrases, and document work above 8,000 estimated tokens. The existing 60,000-token hard size rule remains. A chained infrastructure release plan with an explicit order or risk request now reaches the higher difficulty tier. Low-confidence sidecar results no longer replace a local decision, and malformed outputs fail back to rules. These changes are offline candidates and were not deployed.

`--strict` exits nonzero for unmet fixture expectations, including known annotations, or missing shadow decisions. Negative control against the original classifier exited 1. The fixed classifier exited 0 in both modes on two byte-identical runs.

| Mode | Prior failed fixtures | New passed | New failed | Result SHA-256 |
| --- | ---: | ---: | ---: | --- |
| Rules | 50 | 180 | 0 | `ecbbe5a61be8b363b5cee55fb27270e518c3ac06a1a74351942cd555c6ca5800` |
| Rules with local TF-IDF | 60 | 180 | 0 | `e07eab4299af84e429ab784229a1fc4270f15fa3df7aa7d1ffeba773562e5df1` |

Both modes returned 180 shadow HTTP 200 responses, made zero network attempts, and had zero sensitive requests select a public-only-free route. 130 targeted tests passed, including classifier, gateway, policy, privacy, pinning, replay and paid spillway scenarios.

Comparison with the previous same-input replay shows that the first model changed on 36 rules-only and 67 TF-IDF cases. The lane changed once from public-only-free to paid for rules (the release dependency fixture). The TF-IDF lane changed seven times from paid to public-only-free. This is an offline decision test using the pinned historical registry. It neither measures response quality nor confirms an effect on live billing.

```sh
python tools/router_research/replay_golden.py . /tmp/sovereign-rules.json --strict
python tools/router_research/replay_golden.py . /tmp/sovereign-tfidf.json --local-sidecar --strict
```

No production changes or paid inference.
