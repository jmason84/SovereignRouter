#!/usr/bin/env bash
# smoke.sh: one routing decision per client family through /v1/shadow (no model is called, nothing is spent),
# plus /health. Exit 0 only if every call answers 200. Use as SR_SMOKE_CMD in /etc/sr-deploy.conf.
#
# SR_SMOKE_KEYS_FILE holds one `name=client-key` per line (mode 600, root only). It is read here and
# never printed. Default: /etc/sr-smoke.keys. A missing or empty file fails the check loudly.
set -uo pipefail
: "${GATEWAY_BASE:=http://192.168.0.166:6075}"
: "${SR_SMOKE_KEYS_FILE:=/etc/sr-smoke.keys}"
fail=0
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$GATEWAY_BASE/health" || echo 000)
echo "health: $code"; [ "$code" = 200 ] || fail=1
if [ ! -s "$SR_SMOKE_KEYS_FILE" ]; then echo "no client keys in $SR_SMOKE_KEYS_FILE"; exit 1; fi
if [ "$(stat -c '%a' "$SR_SMOKE_KEYS_FILE" 2>/dev/null)" != 600 ]; then echo "$SR_SMOKE_KEYS_FILE must be mode 600"; exit 1; fi
while IFS='=' read -r name key; do
  case "$name" in ''|\#*) continue;; esac
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -X POST "$GATEWAY_BASE/v1/shadow" \
    -H "Authorization: Bearer $key" -H 'Content-Type: application/json' \
    -d '{"model":"auto","messages":[{"role":"user","content":"smoke test"}]}' || echo 000)
  echo "$name: $code"; [ "$code" = 200 ] || fail=1
done < "$SR_SMOKE_KEYS_FILE"
exit "$fail"
