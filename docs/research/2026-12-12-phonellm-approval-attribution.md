# Cloudflare PhoneLLM Mini Alpha 2 approval attribution

The upstream identifier was `@cf/daily-co/phonellm-mini-alpha-2` and the registry ID was `cloudflare/phonellm-mini-alpha-2`. The approval queue recorded epoch `1797053249`, December 11 at **22:27:29 MST** (December 12 at **05:27:29 UTC**), with five other approvals at the same timestamp. The keeper stored the same timestamp as consumed and logged `testing approved model cloudflare @cf/daily-co/phonellm-mini-alpha-2` at **22:28:02 MST**. The registry backup at 22:30:28 and the new enabled record establish the keeper as the publisher.

## Submitter evidence

The shape of the batch is consistent with the console's single `POST /approvals` form submitting multiple selections. That handler checks the signed-in session, same-origin form, CSRF token and password before writing `{key, at}` for each selection. The persisted file contains only `at` and `key`. It contains no authenticated principal, session reference, request ID, client address or write origin. The approval-file owner matches the console service user, but file ownership alone cannot distinguish a console write from a write through an administrative shell. The retained session table has only ID, CSRF, creation and last-seen fields. No retained session spans the event. The live console launches with `--no-access-log` and had zero log entries in the window.

| Source checked | 05:22 to 05:33 UTC on December 12 |
| --- | --- |
| HomeLab n8n execution history | 27 saved runs across 14 workflow definitions. No saved run spans the approval second. No retrieved workflow graph contained the route key, the approval endpoint or file. Workflows that referenced the router routed inference or fetched metrics or alerts. |
| n8n service log | 53 lines, zero approval or model matches. |
| Cloudflared service journal | 28 lines, zero approval or model matches. This is tunnel-service logging, not an authoritative HTTP-request audit. |
| Machine API nginx log | 23 lines, zero approval or model matches. The console uses a separate ingress route. |
| BrowserOS | 239 service log lines, zero matching action strings. The recent histories from the two available profiles had no approval-page entry. These records cannot rule out a request from another browser or a submission absent from the history. |
| Host and VM activity | A shared Proxmox administrative console shell opened at 05:25:14 UTC. The retained journal and targeted shell-history hits supplied no command or request tying it to the approval. Temporal proximity does not attribute the submission. |

**Conclusion.** The keeper is the verified process that tested and enabled the model. An authenticated console batch is consistent with the evidence. The retained records cannot establish who submitted it or whether it was a person or an automation acting through that path. The checked n8n records do not implicate a workflow. This was a read-only audit and made no production changes or inference requests.

See [registry reconciliation](2026-12-12-registry-reconciliation.md) for the exact registry digests and route count.
