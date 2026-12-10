# Failover and resting models

What the gateway does when a model starts failing. Current as of v0.15.0.

## Inside one request

Any upstream error (HTTP 400 or higher, transport error, hang, slow
"dribble") moves the request to the next candidate. A request makes at most
6 upstream calls (`SOVEREIGN_MAX_UPSTREAM_ATTEMPTS`), the last 2 kept for the
paid spillway when it can engage. Time to first token is bounded at 40 s.

## Across requests (v0.15.0, decision J-2)

A classified failure rests a **scope**. Selection then puts resting entries
behind the healthy ones.

| Failure | Scope that rests | First rest |
|---|---|---|
| 429 for one model | that model | 60 s, or `Retry-After` (1 s to 1 h) |
| 5xx or connection error | that model | 30 s |
| Hang or slow response | that model | 60 s |
| Model not found | that model | 1 h |
| Shared free pool exhausted | every route in the pool | 15 min, or the pool's reset |
| 401 / 403 | every route of that provider | 1 h |
| 402 on a paid route | that provider's paid routes only | 1 h |

- **One probe at a time.** A resting scope admits one request as a probe after
  its rest, and at most 5 minutes after the failure however long the rest is.
  While the probe runs others keep skipping the scope (150 s lease).
- **Failed probe** doubles the rest, up to 4 hours. **A success** restores it.
- **Never empties the list.** If every candidate is resting they are all still
  tried (`circuit_bypassed_only_candidate`).
- **No premium because of errors.** Resting free and paid entries stay ahead
  of healthy premium ones.
- **Pins still win.** An explicit model pin is sent even if the model rests.
- **Operator routing preferences** do not move a resting model to the front.
- **Sticky sessions let go** of a resting model (`sticky_circuit_open`).

Never rests a model: errors caused by the request (400, 413, 422), truncated
tool calls, and the Cloudflare neuron *estimate* (no error was seen).

## Seeing it

- `GET /health` has `breaker.enforced` and `breaker.resting_entries`.
- Route rows list `circuit_open:<model|pool|account>` per skipped entry.
- On streaming responses the `X-Sovereign-*` headers name the first
  candidate, which may not be the one that served. Check the route row.

## Turning it off

Set `SOVEREIGN_BREAKER_ENFORCE=0` and restart the gateway. Failover inside a
request is unaffected.

## Known limits and follow-ups

- Rest state is in memory; a restart forgets it. Earlier plans wanted it kept
  in SQLite.
- The 2026-11-12 plan proposed rolling-window thresholds (open after 5
  failures in 60 s, or over half of 10 or more; 30 s doubling to 15 min).
  v0.15.0 instead rests on the first classified failure, using the tracker
  that had been recording evidence since v0.8.0.
- A 403 can be specific to one model, yet it rests the whole provider until a
  probe succeeds (at most 5 minutes later).
- Repeated 400 rejections from a single route are not acted on automatically.
  They need a look at the request that route is being sent.
