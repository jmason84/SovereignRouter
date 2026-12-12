# Flint quota and sensitive-routing resolution

The private unified registry candidate keeps the production gateway
values for Flint's quotas and quality scores and adopts the keeper's
explicit sensitive spillway exclusion. The updated candidate SHA-256 is
`55ad8c80123bd555d86344e8ad42eab716f3f2e9cca54094afd19f863fb43506`.

| Field | Resolved value | Reason |
| --- | --- | --- |
| `limits` | `{"rpd": 1000, "rpm": 20}` | Keeper omitted limits. Removing them would remove the configured provider-window checks for automatic eligibility. |
| `quota_pool_id` | `openrouter-free` | Keep the explicit registry identifier aligned with the runtime's derived free-pool identity. Runtime derivation already uses the upstream `:free` suffix. |
| `public_data_only` | `true` | Preserve the primary non-public input barrier on normal routes and explicit pins. |
| `sensitive_cleared` | `false` | Preserve the absence of per-model sensitive clearance. |
| `spillway_sensitive_excluded` | `true` | Carry over keeper defense in depth. The sensitive exclusion is checked even in the paid spillway. The real Flint route stays in the public-only-free lane. |
| `quality` and `notes` | Existing gateway values | Keep the complete measured quality map and existing notes in this targeted policy change. |

The rate checks use provider-window accounting in the ordinary route
selection path. Existing explicit pins for permitted public requests
can override those runtime rate checks. This resolution preserves that
behavior and does not introduce a hard provider-wide or pool-wide cap.
The public-data-only check still blocks explicit internal or sensitive
pins. The separate spillway flag protects the route if other eligibility
settings change later.

Run the focused check using the private candidate path:

```sh
unshare -Urnm python tools/router_research/verify_flint_registry.py sovereign-registry-candidate-flint-resolved.json
```

The disposable gateway completed public eligibility, automatic internal
and sensitive rejection, public-only pin rejection for internal and
sensitive requests, automatic RPM and RPD skip paths, derived pool
identity, and the existing public pin quota override. A synthetic paid
clone verified the sensitive spillway flag independently of the real
route's lane and public-only guard. The full candidate loaded in an
isolated gateway and authenticated console, with the same 116 enabled
IDs in order plus six gateway aliases. The candidate contains 181
entries with all eleven keeper-only entries unchanged. Only Flint's
sensitive spillway flag changed from the previous merged candidate.
Mistral Large and GPT-5.5 retain the previous candidate values.

No provider calls, paid inference, or production changes occurred.
