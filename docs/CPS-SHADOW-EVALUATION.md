# Cost-per-success shadow evaluation

Purpose: decide, from evidence, whether ranking tool turns by expected cost per success beats the live order. The shadow logs a `cps` block inside `tier_shadow` on every route row (`routes.jsonl`) and in `/v1/shadow`. Routing is unchanged.

## Run

Leave `SOVEREIGN_TIER_SHADOW` at its default for at least 48 hours of normal traffic with no other router change in the window (frozen baseline).

## Report (read-only, from `routes.jsonl` on VM103)

For tool-bearing rows, per client:

| Measure | How |
|---|---|
| Agreement rate | share of rows where `tier_shadow.cps.agree` is true |
| Proven share | share of rows where `cps.proven` is true (group 0 pick) |
| Disagreements | rows where `cps.pick` != `live_pick`: live model, cps model, both tiers, estimated cost of each |
| Projected cost | sum of estimated cost if the cps pick had served vs live, per day |
| Observed outcome | tool-error rate of the live pick's model for those rows vs the cps pick's model from `tool_outcomes` |

## Decision gate

Enable for Hermes only if, over the window: proven share >= 60%, projected cost <= $2/day for Hermes, and the cps picks' recorded tool-error rate is below the live picks' on the disagreement rows. Enabling needs the owner's ruling that cost per success may override free-first for a flagged client, a per-client flag, and a snapshot. Rollback is flag off plus `/admin/reload`.
