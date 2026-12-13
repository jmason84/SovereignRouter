# December 13 Router follow-up

## Approval trace

Cloudflare aggregate HTTP analytics returned one `POST /approvals` for the Router console host at `2026-12-12T05:27:28Z` (December 11 at 22:27:28 MST), with both edge and origin HTTP 200. The matching user-agent category was browser-like. The application recorded the six-model batch one second later at 22:27:29 MST. This corroborates submission through the console. The records do not distinguish a human from browser automation or identify an individual. Zone Logpull returned HTTP 403 (`auth.forbidden`), the zone had no Logpush jobs, the console host had no matching Access application, and the targeted WAF event query returned no records. Aggregate counts and a browser-like user agent cannot supply a signed-in operator identity.

## Verified offline

- [Draft PR #57](https://github.com/jmason84/SovereignRouter/pull/57) adds a generated approval reference to the queue, success page, and structured console log, with source and the current shared account label. The change keeps the keeper's original model key and timestamp fields. It does not capture passwords, CSRF tokens, or session cookies. The reference does not differentiate people who share the same account. It is not deployed.
- The new console regression initially failed with `KeyError: 'approval_id'`. After the fix, 143 focused tests passed. Tests cover rejected unsigned, wrong-CSRF and wrong-password requests, authorized submission, preservation of old rows, the keeper's consumption of old and new record shapes, plus routing and privacy regressions.
- Rules-only and local TF-IDF decision replays both completed 180/180 with zero network attempts and matched their prior SHA-256 digests. The unchanged fixture acceptance gate still reported 50 failures with rules and 60 with TF-IDF. The gate stays red pending separate classifier and fixture work.
- The OpenRouter importer passed an idempotence check against a freshly fetched 466-model public list. The isolated test preserved the ordered enabled set and every existing model-name lookup. No new route was enabled.

## Read-only production verification and remaining items

The gateway and console reported healthy and the keeper was running. The machine API returned 119 enabled routes plus six aliases, byte-identical to the prior published API snapshot. Its SHA-256 was `149cf5d65793df033010a54d1117d099b3eb82df15537b9e1ebdb9754cdbd2d0`. The latest directly inspected full registry remains 496 records as of the December 12 reconciliation. The public API cannot verify the disabled record count. Current policy revision and usage await authenticated console access. Additional paid benchmarks and changes to live eligibility or deployment were outside this read-only pass. No production changes or paid inference occurred.
