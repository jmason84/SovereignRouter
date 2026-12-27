# Sovereign Router — Evaluation, 2026-12-27

Owner request (2026-12-27): review all development to date and name what
could be improved that we are **not currently moving toward**. This is an
evaluation only — nothing here is implemented, and every item is the
owner's call. Evidence is cited from the soak log, route ledger summaries,
exec docs, and `docs/ROUTING-PRINCIPLES.md` rules 1–14. Where a number
appears below, it was read from those records, not estimated.

## Where the router stands

Production is gateway **v0.15.4** (PR #78, suite 1,585) on VM103, serving
Hermes, OpenClaw, n8n, TwentyCRM (silent since Nov 30), plus battery/paseo.
Live registry ~678 entries (keeper-grown from 575 on Dec 16; 590 on
Dec 24). The arc since November is genuinely strong:

- **The never-dead-end cascade (rule 12, v0.15.2)** closed the worst
  failure class we ever shipped: Dec 15–16 sensitive long-context turns
  hard-failed 429 with zero eligible models (failures 2.5% then 4.5%).
  Dec 17–20 pulsed clean, failures 0.0%, and a 210,022-token sensitive
  turn served inside the wall on Dec 22. Dec 26 proved the other end:
  DeepInfra credit exhausted ~07:58 MT and the cascade spilled 239 Hermes
  turns to paid/premium rather than dead-ending. Availability is solved.
- **Bench depth is real now.** Dec 16 enablement: 264 OpenRouter + 77
  DeepInfra models probed and enabled; DeepInfra alone has 64 enabled
  models ≥200k context, 31 ≥1M. All 466 then-enabled models priced.
- **Observability keeps compounding.** finish_reason (v0.15.3),
  requested_max_tokens + attempt classes (v0.15.4), skip reasons, alert
  chain, daily soak pulse. Every December fix was diagnosed from the
  ledger, not from vibes. That is the project's best habit.
- **Change discipline held:** snapshot-first, CI in every PR (#74–#78),
  card-first merges, exec docs in Drive + board. No deploy in December
  made things worse.

## The cold verdict

The router's problem has moved. In November it was *availability*
(dead lanes, rate-limit walls). In mid-December it was *eligibility*
(zero-candidate turns). Now it is **economics and governance**: the
cascade always gets the job done, and the bill for that guarantee is
growing unmanaged. Dec 21–26 is six straight NOT CLEAN pulses. Failures
stayed ~0% and latency fine throughout — what breached was Hermes cost
(5 straight days over the $1.25 target, peaking $7.97 = 638% on Dec 26)
and n8n escalations. Free share by tokens collapsed 22.4% (Dec 20) →
11.1% → 4.6% → 1.5% → 1.3% (Dec 26). The mission line is "dynamically
optimizes for performance, accuracy, latency, privacy **and cost**" —
four of five are in good shape; cost optimization is now mostly
*alerting*, not steering. Most items below follow from that.

## New observations — not currently being pursued

Ranked by value/effort. Effort: S = a day or less, M = a build like
v0.15.3/4, L = a project.

### 1. Cost steering when the cleared/cheap rung dies (M, high value)
Dec 26: DeepInfra (the only cleared provider) ran dry and 190 premium
serves cost $4.05 in a day. Rule 12 says serve regardless of price —
correct — but nothing in selection prefers *cheap* premium, defers
non-urgent turns, or sheds load shape (e.g. preferring smaller-context
fits) while a rung is dead. Auto top-up (owner-confirmed Dec 27) makes
exhaustion transient, not impossible; the gap still bills at premium.
Options: cheapest-first ordering *within* the premium rung verified
against ledger prices, a second cleared provider so the sensitive bench
isn't single-homed, and a lane-dead cost forecast in the alert
("at current burn, ~$X/day until refill"). Single-homing the entire
sensitive wall on one provider's balance is the largest structural
risk in the system today.

### 2. Free-token-share economics: the bench we built isn't where tokens land (M, high value)
We enabled 341 models Dec 16, yet free token share fell to 1.3%.
The cause is shape, not count: Hermes turns are 60k–210k tokens,
L4+L5 mix 84–100%, and free lanes can't fit or floor-pass them
(rule 13 correctly excludes weak models ≥32,768 tool-bearing tokens).
Nobody is working the actual lever: **private-free long-context depth**
(LC ≥4, >92k) — e.g. the disabled `openrouter/dots-3-note-preview-free`
(524k ctx) probe, Tier 2's 1,346 categorized-but-unimported rows, or
negotiating which Hermes turns truly need 100k+ context (client-side
context hygiene is a router-economics input we never measure).
Until then, "free-first" describes request count, not tokens or dollars.

### 3. Cache economics are unmeasured and probably mispriced (S–M, high value)
Dec 25: 129.4M of 146.0M tokens cached; Dec 24: 37.4M of 45.1M.
Stickiness exists to preserve prompt-cache pricing (rule 1), but the
ledger's cost model and selection order don't visibly account for
cached-input price differences between providers, and we don't report
cache hit rate per model. At 100M+ token days, a few points of cache
efficiency outweigh most model-price differences. Measure first:
cached share + effective $/1M by model in the soak pulse; then decide
whether selection should be cache-aware.

### 4. Targets and alerts no longer match volume reality (S, high value)
Hermes' $1.25/day target was set for a smaller fleet; Dec 22–26 ran
$1.44–$7.97 with alerts firing daily. An alert that fires every day
trains ignoring — the Dec 25 03:00–04:59 burst (743 reqs, $4.46,
authorization unrecorded) is exactly the event the runaway alarm exists
for, and it arrived inside a week of daily cost alerts. Recalibrate:
either raise targets to honest levels with burst/runaway alarms kept
tight, or make targets volume-aware ($ per 1M tokens served). Same for
the L4+L5 >40% alert, which Hermes' standing mix (84–100%) trips
permanently. Keep the §7 rate targets; they still discriminate.

### 5. Small-budget selection guard — the n8n class v0.15.4 didn't close (S–M, medium-high)
n8n escalations: 16.7% (Dec 21) → 5.8% → 12.1% → 11.5% → 10.4% →
7.1% (Dec 26). Retry-all helped; the remainder is reasoning models
burning even doubled budgets on ~900-token calls. The un-pursued fix is
selection-side: don't send small-budget calls to known reasoning-burn
models at all (requested_max_tokens is now logged, so the guard is
buildable from evidence), and/or raise the n8n node budgets. Cost is
trivial ($0.003–0.02/day); the value is escalation-rate honesty and
latency (28.7s median on the old path).

### 6. Keeper registry growth has no governance (M, medium-high)
575 (Dec 16) → 590 (Dec 24) → ~678 (Dec 26): the model-keeper added
~100 entries in ten days, unreviewed, while 79 pre-existing invariant
violations sit open. Auto-adds were right for discovery; there is no
corresponding review cadence, no cap, no report of what the keeper
added or whether those entries ever serve. Every unreviewed entry is
seed quality + seed price making real selection decisions. A weekly
keeper digest + invariant-violation burn-down would close the loop;
today growth is one-directional.

### 7. Client volume governance is absent by design — revisit the design (S to decide, M to build)
No caps is a standing owner ruling (Oct 31) and this evaluation does
not propose reversing it. But between "cap" and "nothing" there is
unbuilt middle ground: per-client burst attribution in the daily pulse
(which session/profile drove a 3 AM burst), soft steering above target
that actually engages (rule 4's levels 1–3 steer-cheaper vs Hermes'
L4+L5 mix means it rarely binds), and a dead-client policy (crm silent
28 days, still holding a target and lanes). The router currently
cannot answer "who spent this?" below client granularity.

### 8. Quality scores are still mostly seeds where it matters (M, medium)
Rule 13's floor and quality-first ordering both consume quality scores;
code/reasoning are ~100% seeds, long-context mostly seeds, and the
341 Dec 16 additions are seed-scored. We are making floor decisions
(excluding models from big tool turns) on unmeasured numbers. The
battery exists; what's missing is a scheduled measurement cadence tied
to score expiry (LC scores expired Dec 27; Dec 13/19 cohorts already
past) instead of one-off passes. `tools/reprobe.sh` being broken since
the Nov 24 audit is the blocker nobody has picked up.

### 9. Documentation drift inside the repo (S, medium)
ROUTING-PRINCIPLES still headlines "v0.6.0, 2026-11-12", its Current
shape section describes 81 models, rule 9's byte-identity claim needed
a Dec 16 correction note, and the v0.16.0 roadmap (commercial/no-code
expansion, Leaf 00T–04 commits Dec 24) is advancing while the
operational remainders above sit open. None of this breaks routing;
all of it taxes the next reader — including future us mid-incident.
A docs-truth pass is cheap and overdue. The mission-line formalization
offered Dec 2 is still untaken.

### 10. Resilience gaps from the Nov 24 audit that never closed (S–M, medium)
Prometheus/exporter no-auth on LAN, no external alert-chain watchdog
(the chain watches everything except itself), Grafana/observability
auth posture, and the OpenClaw upstream_400 class (29 spillway
failures Dec 16, quiet since at low volume — untested, not fixed).
Individually small; collectively they are the difference between
"homelab-grade" and the product the v0.16 roadmap wants to ship.

## Known remainders — already logged, not new

For completeness, already on the books and not re-argued here:
live-registry (~678) vs git-seed (170) reconciliation; 79 invariant
violations + 3 baseline `public_data_only` entries; GHCR digest swap
for the VM103-built image; explicit premium alias for Hermes still 403
(cascade-only); Cloudflare pool reset timing / $5 Workers Paid
decision; 14 UnoRouter consent clicks + kilo/glyph-cluster posture
hold; score-expiry cliffs; Cerebras trial funding; OpenClaw
`sovereign/code` + `sovereign/long` allowlist; zai/glm-5.3 flag
anomaly; nRouter `card_required` gate; Week-2 soak gate (open since
Nov 15 — the soak is now the de facto permanent monitor and should
probably be ratified as such).

## Suggested order, if the owner wants one

1. Recalibrate targets/alerts (#4) — hours, restores signal value.
2. Cache measurement in the pulse (#3) — small, informs everything.
3. Small-budget guard (#5) — closes the last December breach class.
4. Second cleared provider / premium-rung cost ordering (#1).
5. Private-free long-context depth (#2) — the real free-share lever.
6. Keeper governance + invariant burn-down (#6), battery cadence (#8).
7. Docs-truth pass (#9) alongside any of the above.

Nothing here requires weakening rule 12 or the no-caps ruling. The
router learned to never say no; the next phase is making "yes" cheaper
and better attributed.
