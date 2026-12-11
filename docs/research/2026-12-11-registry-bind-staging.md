# Registry parity staging rehearsal

## Live evidence

The authenticated December 11 console showed 181 total routes, including
116 enabled and 65 disabled. The machine catalog still returned 105
enabled routes and six aliases. The first 105 console IDs matched the
gateway order by count and an ordered-list fingerprint. The 11
console-only IDs include all nine previously observed and two later
entries, `nvidia/inkling-2-mini` and
`kilo/nemotron-3-nano-omni-30b-a3b-reasoning-free`. The public proxy
reported `CF-Cache-Status: DYNAMIC`. The count difference is verified.
The exact production file inodes and the publishing action are still
open. The console count rising from 114 to 116 also shows that its
inventory view was not a frozen snapshot.

The live mount layout uses a single registry-file bind for the console
and a parent-directory bind for the gateway. A file bind can hold the old
inode after a publisher atomically replaces the pathname. The gateway's
registry watcher can follow the replaced pathname through its directory
mount. This mechanism is reproduced below.

## Isolated staging

Run from the repository root with Python 3.12 and gateway dependencies:

```sh
unshare -Urnm python tools/router_research/stage_registry_bind.py --extras 9
unshare -Urnm python tools/router_research/stage_registry_bind.py --extras 11
```

The command uses throwaway user, network and mount namespaces. It runs
the console with a disposable login and the gateway with an in-process
ASGI transport. All registry data is a committed fixture plus nine or eleven
synthetic provider routes. No actual provider is invoked. The pinned
console source supplies the route rendering and authentication logic.
The test harness intercepts only the console inventory path to point it
at each test mount. It does not substitute the console's model table.

| Check | Observed |
| --- | --- |
| Baseline | Both views show 114 and 116 enabled routes in their respective runs. |
| Atomic replacement with legacy file bind | Gateway shows 105. Console remains at its prior 114 or 116. The legacy file mount and current pathname have different inodes. |
| Atomic replacement with registry-only directory bind | Console and gateway show the same 105 enabled IDs in the same order. Both new paths resolve to the new inode. |
| Console mount boundaries | The read-only mount contains only the registry. Write attempts fail with EROFS. Client and private state files are outside it. |
| Invalid JSON | Gateway keeps the last good catalog. Console returns HTTP 500 until a valid file is published. Both views recover on a subsequent valid atomic replacement. |

## Remaining rollout checks

Keep the publisher's validation as a precondition to atomic publication.
Give the console only the registry directory it needs. Coordinate the
gateway and writer paths so they use the same authoritative registry.
Separately review the keeper's existing in-place writer before changing
writer semantics. Compare read-only device/inode and checksum evidence across the host,
console and gateway before attributing this incident to a specific
production write.
No live registry, mount, or service was modified.
