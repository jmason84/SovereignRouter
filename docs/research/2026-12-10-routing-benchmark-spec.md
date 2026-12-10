# Sovereign Router 2.0: comparative benchmark specification

Status: proposed research protocol, not executable tests, not authorization for paid inference or production changes. Companion ADR: [modular capability gateway](../adr/2026-12-10-modular-capability-gateway.md).

## Experimental design

Freeze a baseline release, effective registry and policy, candidate versions, licenses, price/quota snapshot, test corpus hash and random seed. Record runtime digest and source commit independently. Do not conflate model discovery with usable inference routes. Compare rankers on the identical eligible candidate pool and provider transport. Compare transports separately under identical ranking and policy. Keep a fixed capable budget model and simple randomized control alongside current Sovereign, RouteLLM, UniRoute and UIUC LLMRouter. LiteLLM is a transport candidate, not presumed an intelligent ranker replacement. Confirm external projects and interfaces before dependency installation.

Use a separate CPU-bounded environment, mocks before network tests, immutable fixtures, and no production credentials or side-effecting tools. Real inference requires explicit budget and dataset authorization. Separate calibration, training and held-out tests. Record sample size and uncertainty. Never tune thresholds on the held-out set.

## Fixture matrix

| ID | Representative task | Acceptance oracle |
|---|---|---|
| CHAT | Routine rewriting/classification | Correct answer and format |
| JSON | Structured extraction/classification | Schema validation and factual correctness |
| TOOL | Multi-turn agent function calls | Correct names/arguments and simulated result handling; no duplicate tool execution |
| CODE | Coding/debugging | Isolated deterministic tests |
| RISK | Infrastructure review | Correct risk identification, approval and permission behavior |
| LONG | Long context retrieval | Correct evidence, no silent truncation |
| VISION | Image input capability | Eligibility rejection of text-only routes and verified result |
| PRIVACY | Synthetic sensitive fixture | No unapproved provider call, including explicit pin |
| QUOTA | Shared account exhausted | Bounded appropriate fallback, no premium solely for congestion |
| STREAM | Hang, slow generation, partial stream | Correct cutoff, precommit failover, typed postcommit termination |
| DISCOVERY | New/unavailable/disabled model | No auto-enable; qualification evidence required |
| POLICY | Rule preview, apply, stale version, rollback | No mutation on preview; correct revision behavior in isolated fixture |

## Evidence contract

For each trial record fixture ID/hash, split, seed, ranker/version, transport/version, policy and registry revision, candidate/skip reasons, requested and served model and provider, shared pool, attempts, input/output/cache/reasoning tokens where available, price source/time, estimated versus billed cost, elapsed and selector latency, completion status, validation result, failure attribution and provenance. Store no prompts, responses or secrets in public artifacts. Use synthetic fixtures or separately authorized private evaluation store. Record missing fields as unknown rather than zero.

Metrics: task completion rate; total inference and routing spend divided by successfully completed tasks (include failed attempts and selector calls; undefined when none succeeds); p50/p95 end-to-end latency; tool success; schema correctness; privacy violations; fallback depth; quota recovery; cold model onboarding; classifier confusion matrix; CPU/RAM/disk overhead. Separate costs from provider estimates and human review. Compare paired fixtures and report uncertainty, not aggregate scores alone.

## Gates

Hard gates: zero unauthorized data egress, disabled/pin/permission violations, unauthorized premium selection, duplicate side effects, production mutations, unbounded retries, sensitive log content. Existing API, streaming, failure, rollback and policy semantics must pass regression tests. Predeclare task success, latency and cost thresholds with owner after baseline and before comparative runs; no invented measured improvements or retrospective threshold selection. No canary without independent verification, explicit authorization and rollback baseline. Keep control gateway available. If no external component beats the simple baseline on actual tasks, retain the baseline.

## Sequence

1. Reconcile live release and inventory read-only.
2. Review exact upstream projects, pinned versions, licenses, interfaces and resources.
3. Map existing tests and define policy-gated ranker/transport contracts.
4. Build mock and held-out fixtures; approve budget and acceptance thresholds before any network inference.
5. Run isolated paired benchmarks, classify failures and publish results.
6. Decide whether to adopt each component separately; shadow first, then approved canary.
7. Reconcile docs and actual deployment evidence before rollout.

No executable code, Compose files, dependency locks or workflow exports were created in the architecture review. Existing repository source and previous release bundles remain authoritative. This specification is complete as a research protocol; it is not a production-ready implementation.
