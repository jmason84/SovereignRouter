# Registry unification candidate

## Confirmed production split

On VM103, read-only inspection of device, inode and SHA-256 through each
running process showed two distinct files on the same filesystem. The
host and gateway read inode 1452204, 299944 bytes, SHA-256
`6f73445ae582e1414b2ff136a8ccc4ef0851a224b34f6c7407c96bafd204da2f`.
The console and keeper read inode 1451782, 330489 bytes, SHA-256
`9fcef5adeb48b20a1626e5233fd15370de7ccaf9acb6a30cc4ff5e3a7e778d6b`.
The gateway snapshot hash matches the versioned registry. The 105 live
gateway-enabled route IDs matched the first 105 enabled console IDs.
The console showed 116 enabled and 65 disabled routes.

The eleven console/keeper-only enabled route IDs are preserved in
`tools/router_research/prepare_registry_unification.py`. The console
view and the keeper's matching file hash establish the keeper has those
routes, but the keeper file contents were not exported. Fields of shared
entries, including capability, price, limits, clearance, and metadata,
could differ. The merge tool reports every changed field and requires
an explicit conflict decision before materializing a candidate. It
preserves gateway records in place and appends the entire keeper-only
records in keeper order. Synthetic test records are only test inputs.

## Prepare a candidate locally

Capture both original files privately and keep them immutable. On VM103,
read the gateway/current host path and the keeper container's mounted
file via its `/proc/<pid>/root` path. Validate that the captured files
match stable current hashes before creating a candidate. Do not upload
keeper data to the public repository. Once both files are in a private
working directory:

```sh
sha256sum gateway-registry.json keeper-registry.json
python tools/router_research/prepare_registry_unification.py \
  gateway-registry.json keeper-registry.json
python tools/router_research/prepare_registry_unification.py \
  gateway-registry.json keeper-registry.json --candidate registry-candidate.json
```

If shared fields or root metadata differ, review them privately. Re-run
with `--keep-gateway-on-conflict` only after deciding that existing
gateway values win. If a specific keeper change is intended, review and
reconcile that matched row explicitly before a new candidate is
approved. A changed keeper-only set, invalid record, duplicate ID or
duplicate upstream provider/model pair stops the affected preparation.
The tool creates only a new local file. A candidate with eleven new
enabled routes requires separate operational approval before any live
activation. Review their full price, capability, and data-clearance
metadata from the keeper snapshot at that gate.

## Prepared configuration delta

Use one dedicated host directory containing a single authoritative
`registry.json`. Designate this configuration in the actual active
stack definitions after collecting and archiving their current values.
The template below gives the exact environment settings and shared
mount target. Apply deltas to the active services without replacing
their other mounts, keys, settings, ports, or policy database.

| Service | Registry-only mount | Environment delta |
| --- | --- | --- |
| Gateway | `REGISTRY_STORE_DIR:/registry:ro` | `SOVEREIGN_REGISTRY_PATH=/registry/registry.json` |
| Console | `REGISTRY_STORE_DIR:/registry:ro` | `UI_REGISTRY_DIR=/registry` |
| Keeper | `REGISTRY_STORE_DIR:/registry:rw` | `KEEPER_REGISTRY=/registry/registry.json`, `KEEPER_ATOMIC_REGISTRY=1` |
| Report-only discovery, if separately deployed | `REGISTRY_STORE_DIR:/registry:ro` | `KEEPER_REGISTRY=/registry/registry.json` |

Replace `REGISTRY_STORE_DIR` with an approved, explicit absolute host
directory. Remove the prior individual registry-file bind from console
and keeper. Leave their unrelated binds in place. Grant keeper UID
10001 the directory access required to create and replace its registry.
Readers get only a read-only registry directory. The gateway reports
an error on a missing explicitly configured registry at startup.
Registry reload now tracks file identity along with size and mtime.
The legacy paths and writer behavior remain the default until configured.
The keeper's migrated writer validates, backs up, fsyncs, and atomically
replaces the shared file. Use a single writer during cutover.

### Cutover sequence after approval

1. Capture both original registries and the effective Compose files,
   images and permissions. The keeper-mounted file may be reachable only
   through the old mount, so verify its private backup before removing
   or recreating that container.
2. Run full comparison and conflict review. Preserve the eleven full
   route records, then stage the reviewed candidate with its checksum.
3. Validate candidate paths and mounts with the existing container
   security settings. Gate the keeper's scheduled provider activity
   during parity checks. Keep its existing provider keys and schedule
   separate from the new directory. No provider probe is needed.
4. When authorized, apply the candidate and prepared configuration as
   one planned rollout. Check authenticated Models, gateway catalog,
   the device/inode and digest of all three service paths, health, and
   writer publication with a no-inference fixture before scheduled jobs.
5. If verification fails, restore the captured pre-cutover definitions
   and the authoritative gateway snapshot. Preserve the exported keeper
   snapshot separately. Recreating the old keeper mount does not
   recover the formerly detached inode by itself.

## Staging verification

```sh
unshare -Urnm python -m unittest discover -s tests -p test_registry_unification.py -v
unshare -Urnm python tools/router_research/stage_registry_bind.py --extras 11
```

The synthetic candidate had 181 rows, including 116 enabled. Tests
covered full keeper-field retention, duplicate upstream-pair rejection,
conflict review, expected-ID drift, backup preservation, atomic publish,
and preserving the prior inode on validation failure. The real Linux
bind-mount rehearsal demonstrated 116 versus 105 and restored exact
ordered parity with a read-only directory. No production mutation,
credentials, paid inference or provider requests were used.
