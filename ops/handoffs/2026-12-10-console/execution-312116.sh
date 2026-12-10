set -eu
root=/root/sovereign-router-v05
release="$root/releases/policy-a29c0654"
install -d -m 755 "$release"
cd "$release"
git init -q
git fetch -q --depth 1 https://github.com/jmason84/SovereignRouter.git a29c065471f0da29ca2d0fe1c78b265f4e164066
git checkout -q --detach FETCH_HEAD
test "$(git rev-parse HEAD)" = "a29c065471f0da29ca2d0fe1c78b265f4e164066"
img=192.168.0.28:5000
printf '%s\n' "FROM $img/sovereign-router:v0.14.0" "COPY --chmod=644 src/operator_policy.py src/gateway.py src/governor.py /app/" > Gateway.release
docker build --pull=false -q -f Gateway.release -t "$img/sovereign-router:policy-a29c0654" .
printf '%s\n' "FROM $img/sovereign-router-console:910b9d0" "COPY --chmod=644 src/operator_policy.py console/src/router_ui.py /console/" > Console.release
docker build --pull=false -q -f Console.release -t "$img/sovereign-router-console:policy-a29c0654" .
echo IMAGES_BUILT
