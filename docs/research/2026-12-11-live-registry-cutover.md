# Sovereign Router live registry cutover — 2026-12-11

The authorized VM103 cutover completed on December 11, 2026 (America/Denver). The gateway, console, and keeper all mounted the same registry file (device 64512, inode 1452216 at acceptance). SHA-256 at acceptance: `d543c27ec5a60b70a1e3255877068f7c056a9794d5e969deaeae8132d100bbfd`.

The registry retained 181 records, including all 11 keeper-only records. Six public-only free additions were enabled and the five priced additions remained disabled. The healthy gateway advertised 111 enabled registry routes in order and six aliases. The console was healthy and returned HTTP 200 on its login endpoint. The authenticated isolated console rendered the same 111 enabled IDs in gateway order. The keeper reported ready on its normal 03:20 schedule after an explicit check found no due daily run or pending paid approvals. The cutover and metadata review sent zero provider inference requests.

The deployment applied the shared-directory and atomic writer changes from `40e0fdc93cedd9426e25609b0c36a4f8a03ffeaa` on top of the verified running images. The gateway and console receive read-only registry mounts. The keeper owns the writable mount. Both original registries, active gateway Compose files, and service inspection records were captured privately on VM103 before recreation. The prior console and keeper had kept an old detached inode. A rollback that recreates them must bind the separately backed up keeper file to recover those exact previous views. Copying the old Compose strings without remapping that source would attach the old gateway registry to both. The gateway’s prior configuration can be restored independently using its original three Compose files.

## Five priced routes — metadata evaluation

Estimated USD for 1,000 requests, each with 10,000 input and 1,000 output tokens. Provider charges can vary. These routes remain disabled and all are excluded from sensitive spillway.

| Route | Estimate | Evaluation |
| --- | ---: | --- |
| `openrouter/solar-mini-4-5` | $0.140 | First cost baseline for structured extraction and ordinary tool calls. OpenRouter marks the rate as discounted. [Provider](https://openrouter.ai/upstage/solar-mini-4-5) |
| `openrouter/ling-3.0-flash` | $0.273 | First tool-calling and reasoning contender. [Provider](https://openrouter.ai/inclusionai/ling-3.0-flash/providers) |
| `deepinfra/mistral-nemo-instruct-2407` | $0.320 | Useful second-provider baseline for JSON and standard function calling. [Provider](https://deepinfra.com/mistralai/Mistral-Nemo-Instruct-2407) |
| `openrouter/glm-flash-latest` | $0.434 | Long-context contender. Pin a concrete upstream model before comparing results because the alias can change. [Provider](https://openrouter.ai/z-ai) |
| `siliconflow/qwen2.5-7b-instruct` | $0.550 | Registry estimate. Confirm current model access and billing before scoring. [Provider docs](https://docs.siliconflow.com/en/userguide/capabilities/text-generation) |

A live benchmark remains pending. Use the same synthetic requests on all five routes and record tool-call validity, JSON schema adherence, latency, tokens, errors, provider and model actually used, and billed cost. Treat existing registry quality scores as preliminary.
