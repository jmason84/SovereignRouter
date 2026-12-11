# Verified registry unification candidate

Both read-only VM103 snapshots matched their recorded SHA-256 values.

| File | Routes | Enabled | SHA-256 |
| --- | ---: | ---: | --- |
| Gateway | 170 | 105 | `6f73445ae582e1414b2ff136a8ccc4ef0851a224b34f6c7407c96bafd204da2f` |
| Keeper | 181 | 116 | `9fcef5adeb48b20a1626e5233fd15370de7ccaf9acb6a30cc4ff5e3a7e778d6b` |
| Draft candidate | 181 | 116 | `e62b7c9a247d805433cb49d8aecc84cf1b4bd7e000c2da84dccbf14b479c8735` |

The gateway set was a subset of the keeper set. Exactly eleven records
were keeper-only. The candidate preserves the original 170 gateway
records and appends the eleven complete keeper records in their original
keeper order. Six added records belong to the public-only-free lane
and five to the paid lane. All eleven are marked spillway-sensitive
excluded. No root metadata differed.

The candidate retains gateway values for the three shared entries with
differences. Two differences concern tooling source and verification
expiry. The third also changes limits, quota grouping, quality metadata
and sensitive spillway eligibility. Resolve that policy difference
explicitly before approving a cutover. The full value-level comparison
and deployable-format draft are stored privately.

The production registry loader accepted the draft. An isolated test sent
the same draft to the gateway and authenticated console. Their enabled
route IDs matched exactly and in order for all 116 entries. The gateway
also advertised its six aliases. The test ran in a disposable network
namespace with an upstream tripwire. No production change or provider
request was made.
