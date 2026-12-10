set -eu
cd /root/sovereign-router-v05/deploy
test "$(docker inspect -f '{{.Config.Image}}' sovereign-router-v05-gateway)" = '192.168.0.28:5000/sovereign-router:v0.14.0'
install -d -m 755 /root/sovereign-router-v05/state/operator-policy
test ! -e operator-policy.override.yml
cat > operator-policy.override.yml <<'YAML'
services:
  gateway:
    image: 192.168.0.28:5000/sovereign-router:policy-a29c0654
    pull_policy: never
    environment:
      OPERATOR_POLICY_DB: /app/state/operator-policy/policy.sqlite
YAML
dc() { docker compose -p sovereign-router-v05 -f docker-compose.v05.yml -f docker-compose.override.yml "$@"; }
rollback() { dc up -d --no-deps --no-build gateway; }
if ! dc -f operator-policy.override.yml up -d --no-deps --no-build gateway; then rollback; exit 1; fi
for i in $(seq 1 18); do
 if docker exec sovereign-router-v05-gateway python -c "import urllib.request,json; assert json.load(urllib.request.urlopen('http://127.0.0.1:6075/health',timeout=3))['status']=='ok'"; then
 docker exec sovereign-router-v05-nginx nginx -t && docker exec sovereign-router-v05-nginx nginx -s reload
 echo POLICY_GATEWAY_READY; exit 0
 fi
 sleep 2
done
rollback
exit 1
