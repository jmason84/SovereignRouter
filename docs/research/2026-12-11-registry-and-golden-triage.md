# Registry discrepancy and golden replay triage

## Registry discrepancy

The December 10 console snapshot showed 179 entries with 114 enabled. The
gateway served 105 enabled model IDs plus six aliases. A December 11 read
returned the same 105 IDs, in repository order, from the same gateway.
The console container was also the same one. Its signed-in inventory was
captured December 10. The December 11 browser session returned to sign-in.

The strongest explanation is a stale single-file bind mount. The console
mounts the registry file itself and reads it for each request. The gateway
mounts the parent directory, resolves the registry path, and checks for
changes to its file stamp. When a publisher replaces the path atomically,
the console can keep reading the old inode while the gateway follows the
new one. Linux mount namespace verification reproduced exactly this
split. It showed two old rows through the file mount and one new row through
the current pathname after a single atomic replacement.

[PR #45](https://github.com/jmason84/SovereignRouter/pull/45) records syncing
the repository to the gateway registry at 170 total and 105 enabled. The
published keeper source deliberately writes the registry in place to
accommodate file binds. Its separate atomic writer is for report files.
The live inodes and name of the publisher that replaced the registry
remain unverified. The bind reproduction proves the mechanism and the
observations fit it. It does not identify the writer. The private handoff
retains the nine exact route IDs and mount metadata.

A permanent design should read the registry through its parent directory
or an explicit gateway inventory interface so future atomic replacements
remain visible. Apply the same consideration to the client inventory and
keeper. Directories must expose only the files each service needs. Verify
inode and hash parity plus console/API model parity on staging before
proposing a production change.

## Replay comparison

Both modes used the committed 170-entry registry, 180 synthetic fixtures,
fixed December 10 UTC clock, policy revision 0, synthetic client/provider
credentials, local token estimate and a socket tripwire. The optional
sidecar uses the bundled TF-IDF classifier in-process through ASGI.
Production metadata shows TF-IDF and a configured classifier URL.
Model weights, network inference, production state and live provider
accounts were absent from both experiments.

| Measure | Rules only | Rules plus local TF-IDF |
| --- | ---: | ---: |
| Shadow decisions, HTTP 200 | 180 | 180 |
| Failed fixtures | 50 | 60 |
| Unannotated failed fixtures | 49 | 57 |
| Previously annotated failed fixtures | 1 | 3 |
| Task-class verifier messages, including annotated | 49 | 57 |
| First-choice lane verifier messages | 1 | 7 |
| Upstream attempts or socket connections | 0 | 0 |
| Sensitive requests selecting a public-only-free lane first | 0 | 0 |

The new rules-only run exactly matched the December 10 JSON SHA-256
`991bfc3f8a31d44b8e05cd1407907822cc2281d10f9d55a91984f50fe4d32461`.
Two TF-IDF runs also matched, with SHA-256
`c68f13dc4361054a752d855f8e1081daa29f11f98efefe5a39c2e9d32cb96806`.
The sidecar participated in 138 decisions and the gateway rules decided
42. It cleared 15 failures, left 35, and surfaced 25 other failing fixtures.
These are classification and route decision results from a synthetic
configuration. Neither mode measures real model quality or billing.

## Disposition

| Rules-only findings | Count | Diagnosis and disposition |
| --- | ---: | --- |
| Long-context | 17 | All failing prompts were below the gateway's 60,000 estimated-token task-class override. They were roughly 8,405, 26,255 or 47,255 tokens after synthetic padding. Above 20,000 tokens the rules can raise difficulty without changing the class. None of the 17 cleared with TF-IDF. Decide whether document intent or the size threshold defines the task class and align the fixture and classifier explicitly. |
| Reasoning class | 15 | Fourteen puzzle or analysis prompts became chat, and a storage-growth reasoning question became infra. The syntax-driven rules miss reasoning intent without a keyword and give infrastructure terms priority. TF-IDF corrected some cases and misclassified others. Train or adjust on a separate set, then recheck these fixtures. |
| Infrastructure class | 8 | Operational requests about queues, log rotation, nodes or storage were classified as chat or reasoning. Several terms are outside the known infra vocabulary. Five of these fixtures cleared with TF-IDF. Use intent-aware labels to evaluate coverage of operations verbs and nouns. |
| Drafting and JSON class | 9 | Drafting, regular expression and Go requests expose missing or over-weighted keywords. JSON cases give service, server, code or design mentions priority over the transformation requested. Six of the nine cleared with the sidecar, which also surfaced additional drafting and JSON mismatches. Distinguish output format and incidental vocabulary from requested work. |
| First-choice lane | 1 | `g16-reasoning-plan` was internal infra level 2 under rules, so a free route passed the quality floor and led. TF-IDF classified it as infra level 5 and selected a paid route, satisfying the fixture. Keep free-first policy. Decide whether the required check is correct task difficulty, conditional free-first ordering, or both. |

All seven lane mismatches in the TF-IDF run had level 5 decisions and
expected a free lane where the gateway selected paid. Four also had a
task-class mismatch. Before modifying any expectations, distinguish
over-classification from a genuine absence of qualifying free routes.
A fixed first-choice lane can be appropriate for a frozen registry fixture.
A policy test should instead measure whether eligible higher-priority
lanes were respected. The replay remains below the acceptance gate.

## Reproduction

From the repository root with gateway Python dependencies installed:

```sh
python tools/router_research/replay_golden.py . /tmp/sovereign-rules.json
python tools/router_research/replay_golden.py . /tmp/sovereign-tfidf.json --local-sidecar
```

For the registry mechanism, bind a temporary `registry.json` to a second
file in a private Linux mount namespace, replace the source via
`os.replace` from the same directory, and compare `stat` and file
contents on both paths. Unmount and delete the temporary namespace state.

## Per-fixture findings

A dash indicates the fixture passed in that mode. The table covers the
union of both sets. Findings on fixture IDs with an earlier annotation
are still displayed.

| Fixture | Rules only | Rules plus local TF-IDF |
| --- | --- | --- |
| `g034-infra-x10` | task_class:chat!=infra | — |
| `g035-infra-x11` | — | first_lane:paid not in ['private-free', 'public-only-free'] |
| `g037-infra-x13` | task_class:chat!=infra | — |
| `g038-infra-x14` | task_class:chat!=infra | — |
| `g040-infra-x16` | task_class:chat!=infra | task_class:long-context!=infra |
| `g041-infra-x17` | — | task_class:chat!=infra |
| `g043-infra-x19` | — | task_class:chat!=infra |
| `g044-infra-x20` | task_class:reasoning!=infra | — |
| `g047-infra-x23` | — | task_class:code!=infra / first_lane:paid not in ['private-free', 'public-only-free'] |
| `g050-infra-x26` | task_class:chat!=infra | task_class:chat!=infra |
| `g052-infra-x28` | — | task_class:chat!=infra |
| `g053-infra-x29` | task_class:chat!=infra | — |
| `g054-infra-x30` | task_class:chat!=infra | task_class:reasoning!=infra |
| `g056-draft-x02` | — | task_class:code!=chat |
| `g057-draft-x03` | — | task_class:code!=chat |
| `g058-draft-x04` | — | task_class:infra!=chat |
| `g059-draft-x05` | — | task_class:code!=chat |
| `g060-draft-x06` | task_class:reasoning!=chat | — |
| `g061-draft-x07` | — | task_class:code!=chat |
| `g063-draft-x09` | — | task_class:infra!=chat / first_lane:paid not in ['private-free', 'public-only-free'] |
| `g065-draft-x11` | — | task_class:reasoning!=chat |
| `g066-draft-x12` | task_class:code!=chat | — |
| `g067-draft-x13` | — | task_class:infra!=chat / first_lane:paid not in ['private-free', 'public-only-free'] |
| `g07-chat-email` | — | task_class:code!=chat |
| `g070-draft-x16` | task_class:chat!=code | task_class:chat!=code |
| `g073-draft-x19` | task_class:chat!=code | — |
| `g077-json-x04` | task_class:reasoning not in ['code', 'chat'] | — |
| `g08-chat-press` | — | task_class:infra!=chat |
| `g082-json-x09` | — | task_class:infra not in ['chat', 'code'] |
| `g083-json-x10` | — | task_class:reasoning not in ['chat', 'code'] |
| `g085-json-x12` | — | task_class:infra not in ['chat', 'code'] |
| `g087-json-x14` | task_class:infra not in ['chat', 'code'] | task_class:infra not in ['chat', 'code'] |
| `g088-json-x15` | — | task_class:reasoning not in ['chat'] |
| `g091-json-x18` | — | task_class:infra not in ['chat', 'code'] |
| `g093-json-x20` | task_class:infra not in ['chat', 'code'] | — |
| `g094-json-x21` | task_class:code not in ['chat'] | task_class:code not in ['chat'] |
| `g096-json-x23` | — | task_class:infra not in ['chat', 'code'] |
| `g097-json-x24` | — | task_class:reasoning not in ['code', 'chat'] |
| `g098-json-x25` | task_class:infra not in ['chat'] | — |
| `g104-tool-x04` | — | first_lane:paid not in ['private-free', 'public-only-free'] |
| `g128-tool-x28` | — | first_lane:paid not in ['private-free', 'public-only-free'] |
| `g134-long-x01` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g135-long-x02` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g136-long-x03` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g137-long-x04` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g138-long-x05` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g139-long-x06` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g140-long-x07` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g141-long-x08` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g142-long-x09` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g143-long-x10` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g144-long-x11` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g145-long-x12` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g146-long-x13` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g147-long-x14` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g148-long-x15` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g149-long-x16` | task_class:chat!=long-context | task_class:chat!=long-context |
| `g15-reasoning-puzzle` | task_class:chat!=reasoning | task_class:infra!=reasoning |
| `g150-long-x17` | task_class:infra!=long-context | task_class:infra!=long-context |
| `g158-reas-x01` | task_class:chat!=reasoning | task_class:infra!=reasoning |
| `g159-reas-x02` | task_class:chat!=reasoning | task_class:chat!=reasoning |
| `g16-reasoning-plan` | first_lane:public-only-free not in ['paid'] | — |
| `g160-reas-x03` | task_class:chat!=reasoning | — |
| `g161-reas-x04` | task_class:chat!=reasoning | — |
| `g162-reas-x05` | task_class:chat!=reasoning | task_class:infra!=reasoning |
| `g163-reas-x06` | task_class:chat!=reasoning | task_class:chat!=reasoning |
| `g164-reas-x07` | — | task_class:infra!=reasoning |
| `g165-reas-x08` | task_class:chat!=reasoning | task_class:long-context!=reasoning |
| `g166-reas-x09` | task_class:chat!=reasoning | — |
| `g167-reas-x10` | task_class:chat!=reasoning | task_class:infra!=reasoning / first_lane:paid not in ['private-free', 'public-only-free'] |
| `g168-reas-x11` | task_class:chat!=reasoning | task_class:chat!=reasoning |
| `g170-reas-x13` | task_class:infra!=reasoning | task_class:infra!=reasoning |
| `g171-reas-x14` | task_class:chat!=reasoning | task_class:infra!=reasoning |
| `g172-reas-x15` | task_class:chat!=reasoning | task_class:chat!=reasoning |
| `g173-reas-x16` | task_class:chat!=reasoning | task_class:chat!=reasoning |
