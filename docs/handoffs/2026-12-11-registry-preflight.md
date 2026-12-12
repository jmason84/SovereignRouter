# Sovereign Router registry migration continuation

Draft [PR #49](https://github.com/jmason84/SovereignRouter/pull/49) contains the staged shared-registry migration. Source snapshot `40e0fdc93cedd9426e25609b0c36a4f8a03ffeaa`. The VM103 production preflight confirmed the file split and verified both rollback registries, the three gateway Compose sources, the console stack definition, and service permission and image identity evidence. The raw rollback archive and live candidate are retained privately. No production deployment or paid inference occurred.

| Repository path | Suggested commit subject |
| --- | --- |
| `src/gateway.py` | `feat(registry): watch configured registry path and inode` |
| `console/src/router_ui.py` | `feat(console): support a scoped registry directory` |
| `console/src/keeper.py` | `feat(keeper): publish validated registries atomically` |
| `console/src/discovery.py` | `feat(discovery): read the shared registry path` |
| `tools/router_research/stage_registry_bind.py` | `test(staging): reproduce registry mount divergence` |
| `tools/router_research/prepare_registry_unification.py` | `feat(staging): compare and merge registry snapshots` |
| `tools/router_research/verify_flint_registry.py` | `test(staging): check Flint quota and privacy gates` |
| `tests/test_registry_unification.py` | `test(registry): cover preservation, validation and publication` |
| `docs/research/2026-12-11-registry-bind-staging.md` | `docs(registry): record observed and reproduced split` |
| `docs/research/2026-12-11-registry-unification.md` | `docs(registry): specify shared-directory migration` |
| `docs/research/2026-12-11-registry-unification-verified-candidate.md` | `docs(registry): record verified merge inputs and result` |
| `docs/research/2026-12-11-flint-registry-resolution.md` | `docs(registry): record Flint policy resolution` |
| `docs/handoffs/2026-12-11-registry-preflight.md` | `docs(handoff): record verified rollback preflight` |

Prior research assets and exact setup are indexed in [the Router 2.0 handoff](2026-12-11-router-v2-transfer.md). This revision adds the complete sources above. The corresponding downloadable package contains full files, with no snippets or placeholder source.

## Validation and resumption

```sh
git checkout --detach 40e0fdc93cedd9426e25609b0c36a4f8a03ffeaa
unshare -Urnm python -m unittest discover -s tests -p test_registry_unification.py -v
unshare -Urnm python tools/router_research/stage_registry_bind.py --extras 9
unshare -Urnm python tools/router_research/stage_registry_bind.py --extras 11
```

Run the Flint checker against the resolved private JSON with `unshare -Urnm python tools/router_research/verify_flint_registry.py /path/to/sovereign-registry-candidate-flint-resolved.json`. The SHA-256 of that candidate is `55ad8c80123bd555d86344e8ad42eab716f3f2e9cca54094afd19f863fb43506`. It preserves 181 entries, with 116 enabled and all 11 keeper-only records intact. The isolated gateway and console agreed in order. The separate historical golden verifier gate still fails.

Before any live rollout, obtain explicit approval and decide whether to activate the five paid keeper-only routes. Verify effective Compose input drift and permissions, then check inode, SHA-256, model list and health parity with no provider calls. Preserve both original registries as separate recovery points.
