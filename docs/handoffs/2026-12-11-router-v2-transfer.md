# Sovereign Router 2.0 repository handoff

This index pins the December 10–11 architecture and isolated replay work.
The source pin below is the draft head before this index was added.
It contains research assets and is separate from the production image.
Keep deployment state, customer workflows, credentials and host configuration
in the private operating record.

- Draft PR [#49](https://github.com/jmason84/SovereignRouter/pull/49)
- Main control `73cf89e9476415feb9809909e5f3f39e09c0dcfc`
- Exact research snapshot `f4259386bac6acae6f7edbdcaa69188851068487`
- [Snapshot CI run 132](https://github.com/jmason84/SovereignRouter/actions/runs/48821691891) passed.
- [Historical v0.15.0 deployment record](../../ops/handoffs/2026-12-09/breaker-v0.15.0-deployment.md)

## File inventory and commit suggestions

| Repository path | Full file role | Suggested commit subject |
| --- | --- | --- |
| `docs/adr/2026-12-10-modular-capability-gateway.md` | Architecture decision | `docs(architecture): record modular gateway decision` |
| `docs/research/2026-12-10-routing-benchmark-spec.md` | Comparative benchmark protocol and gates | `docs(research): specify isolated routing benchmark` |
| `docs/research/2026-12-10-phase0-phase1-audit.md` | Source baseline and component screening | `docs(research): preserve component audit findings` |
| `docs/research/2026-12-10-offline-ranker.md` | Prototype contract and tests | `docs(research): describe offline ranker contract` |
| `tools/router_research/ranker.py` | Offline ranker with grouped eligibility boundary | `research: add policy-constrained offline ranking` |
| `tests/test_offline_ranker.py` | Eight regression tests in repository test discovery | `test: exercise offline ranker constraints` |
| `tools/router_research/replay_golden.py` | ASGI-only replay with optional local TF-IDF sidecar | `research: reproduce golden replay in process` |
| `docs/research/2026-12-10-isolated-golden-replay.md` | Baseline output and runtime-source evidence | `docs(research): record first isolated golden replay` |
| `docs/research/2026-12-11-registry-and-golden-triage.md` | Registry diagnosis and complete 75-case comparison | `docs(research): preserve registry and replay triage` |
| `docs/handoffs/2026-12-11-router-v2-transfer.md` | Handoff index and reproduction sequence | `docs(handoff): index Router 2.0 transfer package` |

The archive includes complete, byte-identical supporting assets from the
source pin in `src/`, selected `classifier/` files, the exact fixture and
historical comparison capture, the original golden verifier, the CI
workflow and routing principles. These supporting files retain their
existing repository names. Restore them by checking out the source pin
if they are needed outside the archive.

## Reproduce in an isolated shell

```bash
git clone https://github.com/jmason84/SovereignRouter.git SovereignRouter
cd SovereignRouter
git checkout --detach f4259386bac6acae6f7edbdcaa69188851068487
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r src/requirements.txt
python -m unittest discover -s tests -p test_offline_ranker.py -v
python -m compileall -q tools/router_research tests/test_offline_ranker.py
python tools/router_research/replay_golden.py . /tmp/sovereign-rules.json
python tools/router_research/replay_golden.py . /tmp/sovereign-tfidf.json --local-sidecar
sha256sum /tmp/sovereign-rules.json /tmp/sovereign-tfidf.json
```

The dependency command installs gateway libraries in the isolated venv.
It does not install or download a provider model. For byte-exact replay
comparison, the original environment used Python 3.12.16, FastAPI 0.141.1,
HTTPX 0.28.1, Pydantic 2.13.4 and Starlette 1.6.0. Repository constraints
in `src/requirements.txt` are ranges. The runner deliberately uses its
heuristic tokenizer fallback and synthetic state. It treats process
integrity and fixture acceptance separately. The verifier remained below
the acceptance gate even though 180 shadow responses were returned in
each mode.

Rules-only JSON SHA-256
`991bfc3f8a31d44b8e05cd1407907822cc2281d10f9d55a91984f50fe4d32461`.

TF-IDF JSON SHA-256
`c68f13dc4361054a752d855f8e1081daa29f11f98efefe5a39c2e9d32cb96806`.

No production deployment, new route, credential, workflow modification,
or model invocation belongs to this change set.
