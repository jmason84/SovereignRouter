set -eu
cd /root/sovereign-router-v05
test -r deploy/docker-compose.override.yml
docker compose version --short
docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' sovereign-router-v05-gateway
command -v git
