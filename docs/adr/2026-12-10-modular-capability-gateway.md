# ADR: Sovereign Router 2.0 — modular capability gateway

Date: 2026-12-10
Status: Owner endorsed architectural direction; implementation, spending, dependency adoption and migration not approved.

## Context
The original June 2026 design called for independent, cost-aware, task-specialized routing for multiple agents and workflows. RouteLLM was successfully deployed and exercised, but its strong/weak pair did not capture different specialist capabilities. UIUC LLMRouter was investigated; its full installation exhausted disk with GPU dependencies, while an isolated copy failed with `ModuleNotFoundError: numpy` and `ModuleNotFoundError: config`. Do not repeat either deployment approach without a resource-bounded reproducible build.

The existing gateway implements policy, provider integrations, classification, quota and failure management, observability and operator controls. Historic audits found tool-task failures despite HTTP success, noisy classifier/tool-error metrics and excessive free-pool fallbacks. Recent releases mitigate failures; current production identity and actual effectiveness must be independently reconciled. Main changelog records v0.15.0; do not infer deployment from source.

## Decision
Retain Sovereign's API, identity, policy, catalog, owner controls, logs and stable client contracts. Evaluate replaceable rankers and transport adapters rather than a wholesale replacement. Candidate engines: current rules; fixed budget model and random control; RouteLLM pairwise baseline; UniRoute research (exact project identity to confirm); UIUC LLMRouter multi-strategy ranking. Evaluate LiteLLM transport independently; avoid duplicated retry and policy ownership.

Pipeline: authenticate -> deterministic eligibility -> pluggable ranking -> provider execution -> validation and outcome ledger. Rankers can only order eligible routes; no learned component may bypass policy. Preserve existing qualified-free/budget/premium doctrine, explicit eligible pins, disabled route exclusions, sensitive-data clearance, no premium escalation solely from congestion, warning-only spend policy, client permissions, streaming/tool contracts and rollback. Separate provider failure from model quality and agent/tool failures. No unrestricted private prompts in ranking services or logs.

Nonchat capability roadmap: explicit operations and input/output types, model/revision identity separate from execution route, modality-specific isolated workers, job status and provenance, metering and license/privacy gates. Discovery is not qualification; new candidates stay disabled pending review and verification.

## Next gate
Read-only reconcile runtime/source/version, registry, policies and historical outcome evidence. Verify upstream projects, licensing, versions and dependencies. Benchmark isolated candidates with a preapproved budget, synthetic or authorized sanitized workloads and predeclared thresholds. Shadow before canary. No production changes under this ADR.

## References
- [Routing principles](../ROUTING-PRINCIPLES.md)
- [Changelog](../../CHANGELOG.md)
- [RouteLLM](https://github.com/lm-sys/RouteLLM)
- [UniRoute research](https://arxiv.org/abs/2502.08773)
- [UIUC LLMRouter](https://github.com/ulab-uiuc/LLMRouter)
- [LiteLLM routing](https://docs.litellm.ai/docs/routing)
- [RouterArena candidate](https://github.com/RouteWorks/RouterArena)

External candidate links require version/license/API verification before adoption. Private operational state and source-document index are maintained separately. No implementation or deployment files were changed in this review.
