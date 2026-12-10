# Research index

Planning and research documents behind the router, so work is checked against
them before anything new is planned. Drive documents are listed by title only
(this repository is public).

## Reviewed 2026-12-09 for failover and routing decisions

| Document | Where | What it settles |
|---|---|---|
| Next-Generation Implementation Plan (2026-11-12) | `docs/SOVEREIGN-ROUTER-NEXT-PLAN.md` | Failure memory named as the core gap; error taxonomy by scope; breaker that never empties the list, with a kill switch; observe-only until J-2 |
| Cycle 1 plan and handoff evaluations (2026-11-12) | `docs/cycles/` | J-2 question and mitigations; single half-open probe; model 429 stays model-only |
| SovereignRouter_Free_First_Routing_Research_Handoff_v3 (2026-11-12) | Drive | Durable scoped cooldowns; no hidden retries |
| Sovereign Router: LLM Routing Research & Decision Brief (2026-11-12) | Drive | Error-classified fallback plus circuit breaker; honour Retry-After; alert-only budgets |
| Sovereign Router: Research, Component Review & GUI Plan (2026-11-19) | Drive | Keep the pool model and failure taxonomy; LiteLLM shadow-only; console plan |
| GROK: Sovereign Router Routing Diagnosis (2026-11-19) | Drive | Sticky sessions stayed locked to failing models; nothing was learned from failures |
| GROK: Sovereign Router Evaluation & Redesign Plan (2026-11-27) | Drive | Circuit breakers, pool headroom guard, capability gate |
| GROK: Sovereign Router Classification, Tiers & Self-Correction (2026-11-27) | Drive | Tier and self-correction design |
| GROK: Router Stress Test (2026-11-28) and round 2 | Drive, `docs/STRESS-TEST-2026-11-28.md` | Depth cap plus no memory causes herding under bursts |
| Universal AI Capability Router roadmap (2026-12-01) | Drive, issue #40 | Planned, not built |
| Sovereign_Router_State_2026-12-08 | Drive | Deployed state before this work |
| Operator dashboard refresh (2026-12-09) | Drive, issue #42 | Console follow-ups |
| Smart Model Routing Architecture, design notes (2026-06-22) | Drive | Lowest-cost model that meets the need, with fallbacks |

## Open items these documents raise

- Persist rest state across restarts.
- Pool headroom / capacity guard.
- Policy question: is "free first" absolute, or may a quality floor override it?
- Private network addresses appear in this public repository.
- Free models marked `public_data_only` receive no traffic while every client
  defaults to `internal`. Owner decision pending.
