# December 12 registry reconciliation

The live registry contains **496 records, 119 enabled and 377 disabled**. Gateway `GET /v1/models` matches the enabled registry IDs in order and adds six aliases. The gateway, console and keeper saw the same registry inode at inspection.

| Snapshot | Records | Enabled | SHA-256 |
| --- | ---: | ---: | --- |
| OpenRouter bulk import | 495 | 118 | `aedde39a28984ed117ca08551416ba0fa120ab5d9d8814010c6e4ea19b4c704b` |
| Live at reconciliation | 496 | 119 | `11fc374aa2cb2fb09c95ec9c88768113d93daaf28e583f50d4aae4adc34249d6` |

The exact bulk snapshot was recovered by checksum from the keeper's preceding-registry backup. The diff found one new record, no removals and no changes to the prior enabled set. The new route ID is `cloudflare/phonellm-mini-alpha-2`, upstream `@cf/daily-co/phonellm-mini-alpha-2`. It was appended already enabled in the paid lane. Its registry flags are `public_data_only=false`, `sensitive_cleared=false`, and `spillway_sensitive_excluded=true`.

## What enabled it

All timestamps are Mountain Standard Time.

- December 11, 22:27:29 — the approval queue contained the Cloudflare provider/model key. The keeper's consumed-approval state recorded the identical timestamp.
- December 11, 22:28:02 — the keeper logged `testing approved model cloudflare @cf/daily-co/phonellm-mini-alpha-2`. The active source's `run_approvals()` passes the approved entry to `add_model()`. That function publishes an enabled entry after the quality checks. The live row is marked `auto_added: 2026-12-11` and cites the keeper's tooling and quality batteries.
- December 11, 22:30:28 — the keeper's pre-write backup matched the exact bulk-import digest. This is the evidence for the transition from 495/118 to 496/119.
- December 12, 03:20:29 to 03:40:46 — the daily run added zero routes and renewed `mistral/mistral-large`, `openrouter/nemotron-3-ultra-free` and `openrouter/nemotron-3.5-super-vl-free`. Those are exactly the three existing records that changed, with no enablement change.

The stored approval establishes what triggered the keeper. It records the provider/model key and timestamp, with no person identity to attribute the approval. The later approval report had rolled forward, so the match uses the retained approval and consumed-approval state, keeper log, backup and current row. The reconciliation used only reads. It made no production changes and sent no inference requests.
