# OpenRouter catalog eligibility and integrated offline checks

The signed-in console showed 466 public OpenRouter listings. The live machine API returned 119 enabled routes and six aliases, byte-identical to the last catalog capture. This pass left production untouched.

The first isolated UI regression failed because the row for a batch variant displayed only “Catalog only.” The fix uses one eligibility function for both the console and disabled-route importer. The console now explains why a row stays catalog-only or why it is eligible for disabled import. The production-facing Catalog remains read-only. On the saved 466-listing feed, the candidate importer produced exactly the same bytes as the prior disabled-only import. Running it again produced the same file and preserved the ordered enabled set and every pre-existing model lookup.

## Deferred activation paths

| Catalog reason | Design and acceptance gate |
| --- | --- |
| Batch API | The documented `POST /api/v1/batches` queues asynchronous work and `GET /api/v1/batches/{id}` retrieves status and results. Keep it separate from synchronous chat. Before enabling, require authorization per operation, safe submission and replay semantics, persisted job ownership, bounded polling, accounting and an explicit retention decision. |
| Output modality | Treat image, audio and video output as distinct response contracts. OpenRouter exposes an image API, and video generation returns an asynchronous job. Before enabling, validate input/output modality, response size and types, streaming or polling behavior, and the billing units applicable to the endpoint. |
| Dynamic or unavailable pricing | Keep the negative price sentinel and malformed/unavailable figures out of fixed-price ranking. Before considering live routing, verify provider-specific terms, actual selected model and response cost, and an enforceable price bound for the particular endpoint. |
| Model-name collision | Keep the existing unique result for a bare upstream model name. The importer preserves that result and checks both model names and canonical router IDs. A future alternative under a distinct route ID needs a registry contract for resolving exact pins without changing bare-name behavior. |

Provider references: [Batch](https://openrouter.ai/blog/announcements/batch-api/), [images](https://openrouter.ai/blog/tutorials/image-generation/), [videos](https://openrouter.ai/blog/announcements/video-generation/), [routing and pricing](https://openrouter.ai/docs/guides/routing/provider-selection).

## Verification

Combined the catalog candidate, approval correlation from PR #57, and classifier and replay gate from PR #58 in a disposable checkout. All **176 selected tests passed**. Rules and local TF-IDF each passed **180/180** in strict mode, byte-identically to the previous fixed outputs. The new authenticated catalog test covers registered routes, disabled-import candidates and all four current exclusion reasons. The CLI test verifies the same reason codes and that the compatible row stays disabled. Syntax and diff checks passed. A Docker build was unavailable in the workspace. The console packaging manifest includes the new shared module and must be included in any deployment build.

No production changes or paid inference.
