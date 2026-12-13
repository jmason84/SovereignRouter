# Operator console, key writer, model keeper and grader. Runs on the router
# image, which already holds Python, FastAPI, uvicorn and the gateway modules.
# No secrets are copied in. Build from the repository root:
#   docker build -f console/Dockerfile -t <tag> .
# The release workflow passes --build-arg GATEWAY_IMAGE=<gateway image@digest> so the
# console is always built on the gateway from the same commit.
ARG GATEWAY_IMAGE=192.168.0.28:5000/sovereign-router:v0.14.0
FROM ${GATEWAY_IMAGE}
USER root
COPY --chmod=644 console/src/*.py src/operator_policy.py src/openrouter_catalog.py tools/tooling_battery.py tools/quality_battery.py /console/
RUN chmod 755 /console
USER sovereign
