# December 8 Hermes request attribution
Verified December 10, 2026. Times below are MST (America/Denver, UTC−7).

## Finding

Hermes’s built-in scheduler fired **Daily Email Triage** (job `a5544957fe06`, enabled, 60-minute interval) 11 times. Its agent loop made all 165 Sovereign Router requests in the matching window. n8n executed Gmail tools on behalf of Hermes. The later experimental workflow `OItgsRhZwmUllJ59` did not run during this window.

The first 165 Hermes rows on December 8 MST span **00:41:45–11:25:08**. Together they total **11,671,595 tokens**. This reconstructs the reported rounded snapshot; the original dashboard capture time is unavailable. The next Hermes request was at 12:25:45. The complete local day had 268 Hermes requests and 17,855,574 tokens; UTC December 8 had 307 and 20,886,572. Local-day client counts were 268 Hermes, 627 n8n and 2 OpenClaw; these are separate client identities.

## Accounting

|Metric|Amount|
|---|---:|
|Input|11,617,313 (99.53%)|
|Of input, cache reads|10,108,512 (87.01% of input)|
|Remaining input|1,508,801|
|Output|54,282|
|Total input plus output|11,671,595|
|Router-recorded cost, USD|0.16143667|

Cached input is included in input. Prompt sizes ranged from 31,730 to 114,206 tokens. Average input was 70,408 tokens/request. The 11 sessions' own API-call counts and usage_audit prompt/completion totals each match the corresponding gateway group exactly. All 165 returned HTTP 200.

|Job start MST|Requests|Input|Output|Cached input|Total|Gmail searches|Gmail gets|
|---|---:|---:|---:|---:|---:|---:|---:|
|00:41:42|9|479513|3535|385792|483048|4|4|
|01:44:42|2|74071|587|30688|74658|2|0|
|02:45:42|9|484236|4185|394560|488421|5|3|
|03:48:42|31|2670686|9810|2498880|2680496|25|4|
|04:55:42|12|681585|3764|574304|685349|7|4|
|05:58:42|18|1495571|5922|1354656|1501493|17|3|
|07:05:42|42|3140615|7618|2954816|3148233|36|4|
|08:14:42|13|813631|3614|697056|817245|6|4|
|09:17:42|15|918585|4432|806656|923017|10|3|
|10:21:42|8|560233|6165|313856|566398|3|7|
|11:23:42|6|298587|4650|97248|303237|2|4|

## Why usage grew

Hermes retained 117 Gmail search results (740,268 characters) and 40 Gmail get results (473,570 characters). These came from **103 distinct search strings and 21 distinct message IDs**. The n8n Gmail Search node defaults to 20 results. Gmail Get uses `simple: false`; that requests the full message representation. The saved tool outputs reached 14,032 characters per search and 13,141 per get. Hermes also recorded 12 Signal send tool results. These are tool executions, not 12 confirmed unique deliveries.

The two largest runs alone made 73 model turns and consumed 5,828,729 tokens. A single tool result can become input on subsequent model turns. The cache counters substantiate repeated context processing. The route ledger does not break tokens down by system instructions, schemas, old turns, Gmail snippets, headers, or bodies. Tool-result character counts measure retrieved data once and cannot be added to token counts. There is no evidence for 11.7 million tokens of unique email text, nor for one model call per email.

|Registry route|Calls|Input|Output|Cached input|Ledger USD|
|---|---:|---:|---:|---:|---:|
|openrouter/nemotron-3-ultra-free|154|10853883|44396|9728096|0.00000000|
|groq/gpt-oss-120b|2|71295|1713|0|0.01172205|
|deepinfra/deepseek-v4-flash-0731|5|396311|5942|243200|0.01390422|
|groq/qwen3.8-27b|4|295824|2231|137216|0.13581040|

## Cross-system evidence and limits

1. VM103 gateway, /app/state/routes.jsonl. Selected client=hermes, sorted in ledger order, local day beginning 2026-12-08T07:00:00Z. The CSV uses local ordinals because the telemetry records do not contain cross-system request IDs.
2. VM112 Hermes, /opt/data/cron/executions.db, /opt/data/state.db and /opt/data/cron/usage_audit.jsonl. Matched gateway timestamps to nonoverlapping builtin job windows, then independently compared every group's call count and both token totals. The schedule/name came from /opt/data/cron/jobs.json.backup-20261209-093040-emailtriage. Cron execution IDs, session IDs and audit fire IDs are separate fields.
3. n8n execution_entity, execution_data and workflow_entity. Matched the saved Gmail Search/Get execution branch of **Google Workspace MCP - Claude Connector** (`blPfABmUMES4oody`) to Hermes tool results. All 157 align by operation and chronological order. Tool result minus n8n stop ranges from −2 ms to +704 ms rounded; the clocks are not perfectly synchronized. Workflow mode is webhook. Other contemporaneous n8n activity alone is not evidence of causation. No unique join key was shared between all three systems.
4. router-ledger.csv carries each request's timestamp, session, cron run, audit fire ID, route, tokens, status and cost. n8n-tool-join.csv carries each matched workflow execution and its tool-result timestamp. No message text, search strings, mailbox IDs, recipients, credentials or raw webhook bodies are published. The cost field is router telemetry, not an invoice.

## Operational implication

Limit the repeated model context: poll and deduplicate by message ID outside the agent loop, classify a compact metadata batch once, fetch bounded excerpts only for ambiguous items and skip duplicate-only runs. Compare live router counts and usage after an approved cutover. This investigation made no schedule or routing changes.
