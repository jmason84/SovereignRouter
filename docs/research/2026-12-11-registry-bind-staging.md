# Registry parity staging rehearsal

## Live evidence

The machine catalog returned 105 enabled routes plus six virtual aliases.
All 105 provider-route IDs matched the repository registry, in order.
The earlier authenticated console count was 114 enabled routes. The
current console request redirected to sign-in, so this pass did not
reconfirm its enabled count. The exact production file inodes and the
identity of the publisher are still open.

The live mount layout uses a single registry-file bind for the console
and a parent-directory bind for the gateway. A file bind can hold the old
inode after a publisher atomically replaces the pathname. The gateway's
registry watcher can follow the replaced pathname through its directory
mount. This mechanism is reproduced below.

## Isolated staging

Run from the repository root with Python 3.12 and gateway dependencies:

```sh
unshare -Urnm python tools/router_research/stage_registry_bind.py
```

The command uses throwaway user, network and mount namespaces. It runs
the console with a disposable login and the gateway with an in-process
ASGI transport. All registry data is a committed fixture plus nine
synthetic provider routes. No actual provider is invoked. The pinned
console source supplies the route rendering and authentication logic.
The test harness intercepts only the console inventory path to point it
at each test mount. It does not substitute the console's model table.

| Check | Observed |
| --- | --- |
| Baseline | Both views show 114 enabled routes. |
| Atomic replacement with legacy file bind | Gateway shows 105. Console remains at 114. The legacy file mount and current pathname have different inodes. |
| Atomic replacement with registry-only directory bind | Console and gateway show the same 105 enabled IDs in the same order. Both new paths resolve to the new inode. |
| Console mount boundaries | The read-only mount contains only the registry. Write attempts fail with EROFS. Client and private state files are outside it. |
| Invalid JSON | Gateway keeps the last good catalog. Console returns HTTP 500 until a valid file is published. Both views recover on a subsequent valid atomic replacement. |

## Remaining rollout checks

Keep the publisher's validation as a precondition to atomic publication.
Give the console only the registry directory it needs. Coordinate the
gateway and writer paths so they use the same authoritative registry.
Separately review the keeper's existing in-place writer before changing
writer semantics. Obtain a live authenticated console count and compare
read-only device/inode and checksum evidence across the host, console and
gateway before attributing this incident to a specific production write.
No live registry, mount, or service was modified.
