# Phase 0/1 checkpoint — 2026-12-10

Scope: read-only production inventory and source/component audit. No inference, installation, deployment, or policy mutation.

## Verified source baseline
Main src/gateway.py blob 8ce4c92dcd6d01148a38a0bc8be0cb4aa530990e, 3,874 lines. src/registry.json blob 6bf5ab71a9b97150b070bc49718095eca150e69a: 170 routes, 105 not explicitly disabled, 21 providers. This is repository inventory, not effective runtime registry. Runtime v0.15.0 tag and healthy container confirmed; private image identity recorded separately. Source-to-image correspondence and effective policy/registry still unverified.
Gateway dependencies (src/requirements.txt): fastapi>=0.115,<1.0; uvicorn[standard]>=0.30; httpx>=0.27; tiktoken>=0.7; pydantic>=2.7. Root requirements.txt returned 404; use src/requirements.txt. Classifier optional embedding dependencies include sentence-transformers and NumPy; TF-IDF stdlib fallback exists. No GPU needed for baseline.

## Boundaries to extract
build_candidates (line 1321) mixes eligibility, cost/quality sort, load spread, holdout and circuit reorder. build_spillway_candidates (around 1540) contains historical clearance/lane exceptions. upstream_body (1779), upstream_headers (1843), call_upstream (1850), _stream_response (3224), _finalize_stream (3842) are transport/validation seam candidates. Keep route eligibility and policy outside any third-party ranker or adapter. Preserve exact existing behavior in golden tests before intentional owner-reviewed changes.

## Migration blockers
- Source permits paid spillway relaxation of provider clearance and client lanes (historical Nov 7 rule); model exclusions remain binding. Later premium guard restricts congestion-only escalation but permits capability-based exception when no paid model qualifies. Do not claim universally fail-closed routing. Review explicit desired contract and tests before migration; no actual disclosure incident established by this source inspection.
- docs/FAILOVER.md: v0.15.0 rest state in memory; restart loses it. Maximum 6 upstream attempts, last 2 reserved for paid spillway when applicable; 40s TTFT. Preserve bounded retry and stream pre/post-commit semantics. No duplicated retry ownership.
- Runtime registry, policy revision, actual deployed source SHA, usage/latency/task success and provider billing baseline remain open. Do not use repo count as active supply.
- External package installation blocked pending dependency pin, hashes, license and advisory review. LiteLLM reported March 2026 compromised 1.82.7/1.82.8 and October 2026 1.107.0 supply-chain incident. No affected-version use inferred. Isolated secret-free environment first, verified artifacts, deny unnecessary egress, no unpinned pip.

## External component findings
- RouteLLM: two-model trained routing; LiteLLM provider calls; mf/sw_ranking require external OpenAI embedding key in documented path. Use pairwise baseline only, check prompt egress. https://github.com/lm-sys/RouteLLM
- UniRoute: unseen-model generalization using representative prompt prediction features, supervised/unsupervised cluster strategies. Research demonstrated >30 unseen LLMs. No deployable upstream package or license established in this audit. Treat as research prototype, not dependency. https://arxiv.org/abs/2502.08773
- UIUC LLMRouter: MIT; OpenClaw adapter supports chat/responses, tool pass-through, streaming, rules, LLM and learned strategies. Prior full install exhausted storage; lightweight copy missing numpy/config. Extract minimal ranking strategy only after resource-bounded reproducible install audit. https://github.com/ulab-uiuc/LLMRouter/tree/main/openclaw_router
- LiteLLM: MIT core, paid enterprise components. SDK transport is first candidate; full proxy duplicates identity and policy and adds database for some features. Custom strategy can bypass built-in filters; never rely on those for Sovereign eligibility. Disable or tightly bound its fallback/retry behavior under Sovereign. Current docs include semantic/complexity/quality/adaptive subrouters; evaluate separately, not assumed equivalent. https://docs.litellm.ai/docs/router/learn/strategies ; https://docs.litellm.ai/docs/router/learn/reliability ; https://www.litellm.ai/security ; https://docs.litellm.ai/blog/security-update-march-2026 ; https://www.cert-in.org.in/s2cMainServlet?VLCODE=CIAD-2026-0053&pageid=PUBVLNOTES02
- RouterArena: Apache-2.0 framework, standardized metrics, evaluation-only data. Never train/calibrate on its test dataset or labels. Supplement with agent-specific synthetic fixtures and independently measured completion. https://github.com/RouteWorks/RouterArena

## Next step
Phase 0 remains partial pending independent runtime readback and performance baseline. Phase 1 documentation-level audit completed; exact package/version/licensing/security and resource feasibility gates remain open. First implementation experiment: dependency-free ranker contract with deterministic reference, test fixture enforcing eligibility, then isolated transport parity mock tests. No third-party install or paid inference until approved gates. No production replacement recommended yet.
